#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""推进待处理队列: 消费 pending.txt 头部 N 个 code, 剩余部分写回; 未拿到终态结果的 code 排到队尾重试。

由 collect job 调用, 保证下一次 push 触发的新一轮能接着跑, 形成自持链路。
**不丢数据**: 本批里任何没有拿到 OK/NOMATCH 终态的 code(失败job/下载失败/查询失败)都会重新入队。
**可终止**: 同一 code 连续失败超过 MAX_RETRY 次后不再入队, 记入 failed.txt, 避免个别坏文件让队列永远归不了零。

用法:
  python3 advance_queue.py <N> <manifest.jsonl> <batch_codes.json> [pending_path]
缺省 pending_path=pending.txt (retry_state.json / failed.txt);
若指定 queues/<year>.txt, 则状态文件为 queues/state_<year>.json, queues/failed_<year>.txt。
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
PENDING = os.path.join(BASE, 'pending.txt')
RETRY_STATE = os.path.join(BASE, 'retry_state.json')
FAILED = os.path.join(BASE, 'failed.txt')
FINAL = ('OK', 'NOMATCH')
MAX_RETRY = 3


def paths_for(pending_arg):
    if not pending_arg or os.path.abspath(pending_arg) == PENDING:
        return PENDING, RETRY_STATE, FAILED
    stem = os.path.splitext(os.path.basename(pending_arg))[0]
    d = os.path.dirname(pending_arg) or '.'
    return pending_arg, os.path.join(d, f'state_{stem}.json'), os.path.join(d, f'failed_{stem}.txt')


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    manifest_path = sys.argv[2] if len(sys.argv) > 2 else ''
    batch_path = sys.argv[3] if len(sys.argv) > 3 else ''
    pending_path, retry_path, failed_path = paths_for(sys.argv[4] if len(sys.argv) > 4 else '')

    if not os.path.exists(pending_path):
        print(f'[queue] {pending_path} 不存在, 跳过')
        return

    with open(pending_path, encoding='utf-8') as f:
        lines = [l.strip() for l in f if l.strip()]

    # 本批实际拿到的结果
    got = {}
    if manifest_path and os.path.exists(manifest_path):
        with open(manifest_path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                got[str(d.get('code'))] = d.get('status')

    # 本批 code 清单
    batch = []
    if batch_path and os.path.exists(batch_path):
        with open(batch_path, encoding='utf-8') as f:
            try:
                batch = [str(x) for x in json.load(f)]
            except Exception:
                batch = []

    if n <= 0:
        print(f'[queue] N={n}, 队列不动 (剩余 {len(lines)})')
        return

    state = load_json(retry_path, {})
    rest = lines[n:]

    retry, dropped = [], []
    for c in batch:
        st = got.get(c)
        if st in FINAL:
            state.pop(c, None)
            continue
        cnt = int(state.get(c, 0)) + 1
        state[c] = cnt
        if cnt >= MAX_RETRY:
            dropped.append((c, st, cnt))
            state.pop(c, None)
        else:
            retry.append(c)

    # 去重(队列里已有的不再重复入队)
    in_queue = set(rest)
    retry = [c for c in retry if c not in in_queue]

    out = rest + retry
    with open(pending_path, 'w', encoding='utf-8') as f:
        if out:
            f.write('\n'.join(out) + '\n')

    with open(retry_path, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=0, sort_keys=True)

    if dropped:
        with open(failed_path, 'a', encoding='utf-8') as f:
            for c, st, cnt in dropped:
                f.write(f'{c}\t{st}\t{cnt}\n')

    ok_n = sum(1 for c in batch if got.get(c) == 'OK')
    nm_n = sum(1 for c in batch if got.get(c) == 'NOMATCH')
    print(f'[queue] 本批 {len(batch)} 个: OK={ok_n} NOMATCH={nm_n} 需重试={len(retry)}')
    print(f'[queue] 消耗 {n}, 队列剩余 {len(out)}')
    if retry:
        print(f'[queue] 重试清单: {retry[:20]}{" ..." if len(retry) > 20 else ""}')
    if dropped:
        print(f'[queue] 超过重试上限, 已剔除: {[d[0] for d in dropped]} (已记入 failed.txt)')
    if not out:
        print('[queue] 队列已清空, 全量处理完成')


if __name__ == '__main__':
    main()
