# Linux 环境验证

## 目的

验证采集流程能否在 Ubuntu runner 上完成一轮完整采集，为是否把生产 workflow 切到 Linux 提供依据。

## 测试方式

用临时 workflow 做隔离验证：

- `runs-on: ubuntu-latest`，Python 3.12
- 安装 Playwright Chromium 与系统依赖
- Cookie 从仓库 Secret 写入 runner 临时目录
- 从 `seed/accounts.json` 建账号库
- `collect_mode=auto`，只读权限，不写数据分支
- 结果只上传 artifact，不影响生产数据库

## 结果

- 单轮采集全部账号成功，无失败
- 账号快照、作品快照与作品数量与本地一轮采集一致
- 粉丝来源以直连精确值为主，部分账号落到备用接口的取整值
- 本轮没有触发浏览器回退，说明直连链路在 Linux 上可用

## 结论与边界

Linux runner 单轮完整采集通过，速度与 Windows runner 接近，且 Actions 计费倍率更低。生产 workflow 已切换到 `ubuntu-latest`，并保留数据分支持久化。

仍需注意：

- 只验证了正常直连路径；整批失败后的浏览器回退尚未在 Linux 上实测。
- 直连请求参数仍按 Windows 桌面环境构造，属于跨平台伪装，长期风控表现需要观察。
- 托管 IP 带来的风控与 runner 操作系统无关，是独立风险。
- 本轮从 seed 建库，没有恢复生产数据分支，不影响云端已有数据；生产切换后的运行已单独验证恢复与写回。

## 建议

当前采用方案 1：生产使用 `ubuntu-latest`，保留数据分支持久化。

1. 优先降低成本与简化 runner：切到 `ubuntu-latest` 并保留数据分支。（已采用）
2. 优先最大稳定性：继续用 `windows-latest`，浏览器回退与指纹完全一致。
3. 不建议在没有补测浏览器回退的情况下直接删除 Windows runner。