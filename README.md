# 沪深主板年报结构化转换 (Release 链路)

单一职责：从巨潮资讯网下载沪深主板上市公司年报 PDF，GNN 结构化转 Markdown，清洗后打包发 GitHub Release。产物不进 git 历史，网盘上传由沙箱侧低并发从 Release 拉取完成。

## 范围
- 板块：沪主板 600/601/603/605 + 深主板 000/001/002/003（含原中小板），共 3500 家
- 年份：2023 年报（2024 年披露）、2024 年报（2025 年披露），按 `code_year` 队列可铺多年
- 数据源：巨潮资讯网 `hisAnnouncement/query` + `static.cninfo.com.cn`

## 链路
`pending.txt` → pick(每轮≤200) → convert matrix(并发5) → collect 打包 → `gh release create r<N>` → 推进 pending.txt → push 触发下一轮

## 队列格式
每行 `code_year`，如 `600000_2023`。

跨年份队列追加注意：collect job 从 run 启动时的旧 SHA checkout，若期间本地往 `pending.txt` 追加了新年份行，push 会被拒；workflow 内置的 `git pull --rebase` 可无冲突合并（已实测：100×2023 + 8×2024 全量保留）。追加年份请追加到**文件尾部**，不要改动头部行序。

## 年份数据可用性（2024 年报，2025 年披露）
- 全量预检 3500 家：命中 3103（88.7%），无年报 382 家（多为已退市，巨潮 `delisted=true`），查询瞬时异常 15 家
- 链路的 `NOMATCH` 为终态，不阻塞队列收敛；`ERR` 会重试

## 网盘目录
`2026网络资料/上市公司年报/沪深主板年报/<年份>年报(<次年>年披露)/{md,pdf}`
新增年份需在沙箱侧 `release_to_drive_mainboard.py` 的 `YEAR_FIDS` 登记目录 fid。
