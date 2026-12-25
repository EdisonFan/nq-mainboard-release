# 沪深主板年报结构化转换 (Release 链路)

单一职责：从巨潮资讯网下载沪深主板上市公司年报 PDF，GNN 结构化转 Markdown，清洗后打包发 GitHub Release。产物不进 git 历史，网盘上传由沙箱侧低并发从 Release 拉取完成。

## 范围
- 板块：沪主板 600/601/603/605 + 深主板 000/001/002/003（含原中小板），共 3500 家
- 年份：已完成 2023、2024；并行推进 2025、2022、2021、2020（每年份 3500 个 `code_year`）
- 数据源：巨潮资讯网 `hisAnnouncement/query` + `static.cninfo.com.cn`

## 链路（多年份并行）
每年份一套独立队列 + 独立 workflow + 独立 `concurrency.group`，可同时运行、互不阻塞：

`queues/<year>.txt` → pick(每轮≤200) → convert matrix(并发5) → collect 打包 → `gh release create r<N>` → 推进 `queues/<year>.txt` → push 触发该年份下一轮

- 并行年份：`convert_2025.yml` / `convert_2022.yml` / `convert_2021.yml` / `convert_2020.yml`（合计最多 20 并发 job）
- 历史单队列：`convert.yml` + `pending.txt`（2023/2024 已完成，队列空）
- 每年份状态独立：`queues/state_<year>.json`、`queues/failed_<year>.txt`

## 队列格式
每行 `code_year`，如 `600000_2025`。

追加新年份：在 `queues/` 新建 `<year>.txt`、复制 `convert_<year>.yml` 替换年份，并在沙箱侧 `release_to_drive_mainboard.py` 的 `YEAR_FIDS` 登记网盘目录。collect job 内置 `git pull --rebase` 处理并发推送。

## 年份数据可用性（2024 年报，2025 年披露）
- 全量预检 3500 家：命中 3103（88.7%），无年报 382 家（多为已退市，巨潮 `delisted=true`），查询瞬时异常 15 家
- 链路的 `NOMATCH` 为终态，不阻塞队列收敛；`ERR` 会重试

## 网盘目录
`2026网络资料/上市公司年报/沪深主板年报/<年份>年报(<次年>年披露)/{md,pdf}`
新增年份需在沙箱侧 `release_to_drive_mainboard.py` 的 `YEAR_FIDS` 登记目录 fid。
