# seed/accounts.json

GitHub Actions 的账号同步清单，只包含公开账号标识：

- `sec_uid`：抖音主页 sec_uid
- `nickname`：展示名
- `profile_url`：主页链接

workflow 每次运行会把这里列出的账号 upsert 到 `state` 分支的数据库；已有账号的历史不会被覆盖，清单外的账号也不会被删除。新增跟踪账号时改这个文件即可，不要在这里放 Cookie 或任何登录凭据。
