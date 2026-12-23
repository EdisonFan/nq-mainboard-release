# 沪深主板年报结构化转换 (Release 链路)

单一职责：从巨潮资讯网下载沪深主板上市公司年报 PDF，GNN 结构化转 Markdown，清洗后打包发 GitHub Release。产物不进 git 历史，网盘上传由沙箱侧低并发从 Release 拉取完成。

## 范围
- 板块：沪主板 600/601/603/605 + 深主板 000/001/002（含原中小板），共 3458 家
- 年份：2023 年报（2024 年披露）起步，按 `code_year` 队列可铺多年
- 数据源：巨潮资讯网 `hisAnnouncement/query` + `static.cninfo.com.cn`

## 链路
`pending.txt` → pick(每轮≤200) → convert matrix(并发5) → collect 打包 → `gh release create r<N>` → 推进 pending.txt → push 触发下一轮

## 队列格式
每行 `code_year`，如 `600000_2023`。
