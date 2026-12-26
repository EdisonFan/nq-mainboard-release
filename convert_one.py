#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单公司年报处理: 巨潮查年报 -> 下载PDF -> GNN结构化转MD -> 清洗 -> 产出 PDF+MD 到 workdir。

单一职责: 只做转换, 不碰网盘。产物由 collect job 打包发 Release, 网盘上传由沙箱侧完成。
用法: python3 convert_one.py <code_year> [--workdir ./work]
  code_year 形如 600000_2023 (代码_年报年度)
"""
import argparse, json, os, re, sys, time

import requests
import pymupdf4llm

# ---- 巨潮接口 ----
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      'Chrome/131.0.0.0 Safari/537.36')
H = {'User-Agent': UA,
     'Referer': 'https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search'}
STOCK_LIST = 'http://www.cninfo.com.cn/new/data/szse_stock.json'
QUERY = 'http://www.cninfo.com.cn/new/hisAnnouncement/query'
PDF_BASE = 'https://static.cninfo.com.cn/'
STOCK_MAP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stock_list.json')
# 排除非全文/修订类
EXCLUDE = ('摘要', '英文', '更正', '补充', '修订', '取消', '提示性', '说明')
ORG_CACHE = {}


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


# ---- 清洗: 与沙箱 md_2018_pipeline.py 同口径, 年份正则参数化 ----
_PIC_BLOCK = re.compile(r'\s*<!-- Start of picture text -->.*?<!-- End of picture text -->\s*', re.S)
_CN_SPACE = re.compile(
    r'(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff\d])'
    r'|(?<=[\d]) +(?=[\u4e00-\u9fff])'
)


def clean_md(md, year):
    md = _PIC_BLOCK.sub('\n', md)
    md = re.sub(r'~~2~~\s*' + re.escape(str(year)[2:]), str(year), md)
    md = md.replace('~~', '')
    md = re.sub(r'</?mark>', '', md)
    md = re.sub(r'</?sup>', '', md)   # OCR 产出的上标标签
    md = _CN_SPACE.sub('', md)
    # 清除孤立代理字符(如 \ud83c), 否则 utf-8 写入抛 UnicodeEncodeError
    md = md.encode('utf-8', 'ignore').decode('utf-8')
    return md


def column_of(code):
    return 'sse' if code.startswith(('600', '601', '603', '605')) else 'szse'


def get_org_id(code):
    """优先从仓库静态 stock_list.json 查 orgId, 缺失时回退巨潮在线列表。"""
    if code in ORG_CACHE:
        return ORG_CACHE[code]
    if os.path.exists(STOCK_MAP_FILE):
        try:
            with open(STOCK_MAP_FILE, encoding='utf-8') as f:
                m = json.load(f)
            ORG_CACHE.update(m)
            if code in m:
                return m[code]
        except Exception as e:
            log(f'  读 stock_list.json 异常 {type(e).__name__}')
    # 回退在线
    try:
        r = requests.get(STOCK_LIST, headers=H, timeout=30)
        r.raise_for_status()
        for x in r.json().get('stockList', []):
            if x.get('code') == code:
                ORG_CACHE[code] = x.get('orgId')
                return ORG_CACHE[code]
    except Exception as e:
        log(f'  查orgId异常 {type(e).__name__}')
    return None


def query_annual(s, code, org_id, year, attempts=4):
    """查某公司年度年报全文。返回 (info, reason)。
    reason: None=命中; 'NOMATCH'=正常返回但无该年报; 'ERR'=请求/解析异常(可重试)"""
    kw = f'{year}年年度报告'
    sedate = f'{year + 1}-01-01~{year + 1}-12-31'
    data = {
        'stock': f'{code},{org_id}',
        'tabName': 'fulltext',
        'pageSize': '30',
        'pageNum': '1',
        'column': column_of(code),
        'category': 'category_ndbg_szsh',
        'seDate': sedate,
        'searchkey': '',
        'secid': '',
        'plate': '',
        'trade': '',
        'isHLtitle': 'true',
    }
    for i in range(attempts):
        try:
            r = s.post(QUERY, data=data, headers=H, timeout=30)
            if r.status_code != 200:
                log(f'  查询 HTTP {r.status_code}')
                continue
            anns = r.json().get('announcements') or []
            annual = [a for a in anns
                      if kw in (a.get('announcementTitle') or '')
                      and not any(w in a['announcementTitle'] for w in EXCLUDE)
                      and a.get('adjunctUrl', '').lower().endswith('.pdf')]
            if not annual:
                return None, 'NOMATCH'
            annual.sort(key=lambda a: a.get('announcementTime') or 0, reverse=True)
            return annual[0], None
        except Exception as e:
            log(f'  查询异常 {type(e).__name__}: {e}')
        time.sleep(1.5 * (i + 1))
    return None, 'ERR'


def resolve_annual(code, org_id, year, attempts=6, nomatch_needed=3):
    """带重试地解析年报。NOMATCH 连续3次才判真无; ERR 非终态。"""
    nm_streak = 0
    for i in range(attempts):
        s = requests.Session()
        info, reason = query_annual(s, code, org_id, year)
        if info:
            return info, 'OK'
        if reason == 'NOMATCH':
            nm_streak += 1
            if nm_streak >= nomatch_needed:
                return None, 'NOMATCH'
        else:
            nm_streak = 0
        log(f'  查询第 {i + 1}/{attempts} 次: {reason}')
        time.sleep(1.5 * (i + 1))
    return None, 'ERR_QUERY'


def make_filename(code, year, info):
    title = info.get('announcementTitle') or ''
    short = (info.get('secName') or '').strip()
    short = re.sub(r'[\\/:*?"<>|\s]', '', short)
    title = re.sub(r'[\\/:*?"<>|\s]', '', title)
    ts = info.get('announcementTime')
    date = time.strftime('%Y-%m-%d', time.localtime(ts / 1000)) if ts else ''
    return f'{code}_{year}_{short}_{title}.pdf'


def download_pdf(info, out_path, attempts=6):
    """下载PDF。非PDF/失败时重试并重建连接。"""
    url = PDF_BASE + info['adjunctUrl']
    for i in range(attempts):
        try:
            resp = requests.get(url, headers=H, timeout=180)
            if resp.status_code == 200 and len(resp.content) > 1000 \
                    and resp.content[:4] == b'%PDF':
                with open(out_path, 'wb') as f:
                    f.write(resp.content)
                return True, len(resp.content)
            log(f'  下载第 {i + 1}/{attempts} 次: HTTP {resp.status_code}, '
                f'{len(resp.content)} 字节')
        except Exception as e:
            log(f'  下载第 {i + 1}/{attempts} 次异常: {type(e).__name__}')
        time.sleep(2 + i * 2)
    return False, 0


def repair_pdf_widgets(pdf_path):
    """修复 PDF 表单 widget 缺失 field_name (pymupdf4llm page.remove_rotation 抛
    ValueError: field name missing)。给无名 widget 补占位名后另存覆盖。"""
    import pymupdf
    try:
        doc = pymupdf.open(pdf_path)
        n = 0
        for pg in doc:
            for w in (pg.widgets() or []):
                if not w.field_name:
                    w.field_name = f'_auto_{pg.number}_{n}'
                    w.update()
                    n += 1
        if n:
            tmp = pdf_path + '.fix'
            doc.save(tmp, garbage=3, deflate=True)
            doc.close()
            os.replace(tmp, pdf_path)
            log(f'  已修复 {n} 个无名表单 widget')
        else:
            doc.close()
        return n
    except Exception as e:
        log(f'  widget 修复异常 {type(e).__name__}: {str(e)[:120]}')
        return 0


def to_markdown_safe(pdf_path, **kw):
    """to_markdown 遇到 widget 缺名崩溃时, 修复 PDF 后重试一次。"""
    try:
        return pymupdf4llm.to_markdown(pdf_path, show_progress=False, **kw)
    except ValueError as e:
        if 'field name' not in str(e):
            raise
        repair_pdf_widgets(pdf_path)
        return pymupdf4llm.to_markdown(pdf_path, show_progress=False, **kw)


def write_manifest(workdir, key, status, filename='', detail=''):
    p = os.path.join(workdir, f'result_{key}.json')
    with open(p, 'w', encoding='utf-8') as f:
        json.dump({'code': key, 'status': status, 'file': filename,
                   'detail': detail}, f, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('key', help='code_year, 如 600000_2023')
    ap.add_argument('--workdir', default='./work')
    args = ap.parse_args()
    key = args.key.strip()
    parts = key.split('_')
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        log(f'参数格式错误: {key} (应为 code_year)')
        return 2
    code, year = parts[0], int(parts[1])
    os.makedirs(args.workdir, exist_ok=True)

    t_all = time.time()
    log(f'=== 处理 {key} ===')

    org_id = get_org_id(code)
    if not org_id:
        log(f'RESULT code={key} status=ERR_ORG')
        write_manifest(args.workdir, key, 'ERR_ORG')
        return 8

    info, qstatus = resolve_annual(code, org_id, year)
    if not info:
        log(f'RESULT code={key} status={qstatus}')
        write_manifest(args.workdir, key, qstatus)
        return 0 if qstatus == 'NOMATCH' else 8

    fn = make_filename(code, year, info)
    log(f'文件名: {fn}')

    pdf_path = os.path.join(args.workdir, fn)
    ok, size = download_pdf(info, pdf_path)
    if not ok:
        log(f'RESULT code={key} status=ERR_DL')
        write_manifest(args.workdir, key, 'ERR_DL', fn)
        return 4
    log(f'PDF下载完成 {size/1e6:.2f}MB')

    t0 = time.time()
    md = to_markdown_safe(pdf_path, use_ocr=False)
    conv_s = time.time() - t0
    if not md or not md.strip():
        # 扫描版PDF(无文本层) -> OCR 兜底
        log('  MD为空, 尝试 OCR 兜底 ...')
        try:
            t1 = time.time()
            md = to_markdown_safe(pdf_path, use_ocr=True,
                                  ocr_language='chi_sim+eng', ocr_dpi=200)
            ocr_s = time.time() - t1
            conv_s += ocr_s
            log(f'  OCR完成 {ocr_s:.1f}s, MD {len(md or "")} 字符')
        except Exception as e:
            log(f'  OCR异常 {type(e).__name__}: {str(e)[:120]}')
    if not md or not md.strip():
        log(f'RESULT code={key} status=ERR_CONV (MD为空)')
        write_manifest(args.workdir, key, 'ERR_CONV', fn)
        return 5
    md = clean_md(md, year)
    md_path = os.path.join(args.workdir, fn[:-4] + '.md')
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(md)
    log(f'GNN转换+清洗完成 {conv_s:.1f}s, MD {len(md)} 字符 -> {os.path.basename(md_path)}')

    log(f'RESULT code={key} status=OK conv={conv_s:.1f}s total={time.time() - t_all:.1f}s')
    write_manifest(args.workdir, key, 'OK', fn, f'conv={conv_s:.1f}s')
    return 0


if __name__ == '__main__':
    sys.exit(main())
