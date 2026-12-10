# 前端 API 使用指南

本指南按用户从打开页面到完成操作的顺序组织。请求和返回示例用于前端联调，接口的完整字段和错误码见 [API 开发说明](./api-design.md)。

## 联调约定

- 下文路径统一加前缀 `/api/v1`。即 `GET /sites` 实际调用 `GET /api/v1/sites`。JSON 请求使用 `Content-Type: application/json`，并沿用应用已建立的认证方式。
- 请求示例使用的是服务端返回的资源 ID。例如创建草稿后保存 `rule_site_version_id`，创建页面后保存 `rule_page_id`。`page_key` 和 `data_item_key` 用于界面识别配置及展示差异。
- 表格中的成功响应只展示当前步骤用到的字段。失败响应按 `code` 分流，提示文案可使用 `message`。时间由 API 以 UTC 返回，展示时可转换为本地时区。
- 列表使用 `page`、`page_size`，并依据 `total` 渲染分页。收到 `204 No Content` 时直接完成界面操作。

## 旅程一 · Maker 首次配置站点并提交

Maker 从站点列表创建站点。创建成功后进入草稿设置页，填写站点设置，再逐页新增页面和数据项。各次保存成功后，才能用返回的 ID 发起对应的后续请求。

| 用户操作 | 调用示例 | 返回和界面处理 |
| --- | --- | --- |
| 打开站点列表 | `GET /sites?page=1&page_size=50` | `200` · `{"items":[],"page":1,"page_size":50,"total":0}`。列表为空时展示创建入口。 |
| 创建示例银行 | `POST /sites`，请求体 `{"site_key":"example_bank"}` | `201` · `{"site_id":1,"site_key":"example_bank"}`。用 `site_id=1` 进入配置。 |
| 创建首份规则草稿 | `POST /sites/1/versions`，提交下方站点设置 | `201` · `{"rule_site_version_id":21,"site_id":1,"base_rule_site_version_id":null,"status":"draft"}`。用版本 ID 打开编辑页。 |
| 加载草稿 | `GET /versions/21` | `200` · `{"version":{"rule_site_version_id":21,"status":"draft"},"site_settings":{"site_name":"示例银行","is_enabled":true},"pages":[]}`。回填设置，展示空页面列表。 |
| 增加来源页面 | `POST /versions/21/pages`，请求体 `{"page_key":"deposit_rates","page_name":"人民币存款挂牌利率","page_url":"https://bank.example/rates"}` | `201` · `{"rule_page_id":71,"rule_site_version_id":21,"page_key":"deposit_rates","change_type":"created"}`。保留页面 ID，打开数据项编辑。 |
| 添加利率数据项 | `POST /pages/71/data-items`，提交下方数据项设置 | `201` · `{"rule_data_item_id":82,"rule_page_id":71,"data_item_key":"demand_deposit_rate","change_type":"created"}`。将返回的数据项加入页面列表。 |
| 提交整版规则 | `POST /versions/21/submit`，无请求体 | `200` · `{"rule_site_version_id":21,"status":"pending","submitted_at":"2026-12-09T00:45:00Z"}`。保存成功后切到版本摘要，展示「待审批」。 |

创建首份草稿时，站点设置随请求一起提交。

```json
{
  "site_name": "示例银行",
  "is_enabled": true,
  "user_agent": "BankPublicInfoCollector/1.0",
  "timeout_seconds": 10,
  "min_interval_seconds": 2,
  "max_retries": 1
}
```

以下配置从页面中提取利率文本，采集时由后端执行百分比转换。

```json
{
  "data_item_key": "demand_deposit_rate",
  "data_item_name": "活期存款利率",
  "selector_type": "css",
  "selector": "#demand-deposit-rate",
  "extract": "text",
  "data_type": "percent"
}
```

**保存或提交失败时**，保留表单输入。收到 `409 duplicate_site_key` 时定位站点标识字段。收到 `422 invalid_selector` 时定位选择器字段。收到 `422 rule_validation_failed` 时，用 `details.errors` 把错误标到对应页面和数据项，如下方示例所示。

```json
{
  "code": "rule_validation_failed",
  "message": "规则配置校验失败。",
  "details": {
    "errors": [
      {
        "field": "pages.deposit_rates.data_items.demand_deposit_rate.selector",
        "code": "invalid_selector",
        "message": "CSS 选择器语法无效。"
      }
    ]
  }
}
```

## 旅程二 · Maker 维护已有规则

站点已有获批版本 `21`。Maker 先查看历史版本，继续编辑自己的草稿或创建新草稿。创建时后端复制当前获批版本，页面和数据项获得新的行 ID。编辑页以草稿详情响应中的 ID 发起更新。

| 用户操作 | 调用示例 | 返回和界面处理 |
| --- | --- | --- |
| 查看规则版本历史 | `GET /sites/1/versions?page=1&page_size=50` | `200` · `{"items":[{"rule_site_version_id":21,"status":"approved","version_no":1}],"page":1,"page_size":50,"total":1}`。可为本人草稿提供「继续编辑」入口。 |
| 基于当前获批版创建草稿 | `POST /sites/1/versions`，请求体 `{}` | `201` · `{"rule_site_version_id":22,"base_rule_site_version_id":21,"status":"draft"}`。已有草稿时，可从列表直接打开，不必再创建。 |
| 载入复制后的页面和数据项 | `GET /versions/22` | `200` · `{"version":{"rule_site_version_id":22,"status":"draft"},"pages":[{"rule_page_id":72,"page_key":"deposit_rates","data_items":[{"rule_data_item_id":83,"data_item_key":"demand_deposit_rate"}]}]}`。此时用 `72` 和 `83` 编辑草稿。 |
| 调整站点请求设置 | `PATCH /versions/22`，请求体 `{"timeout_seconds":15}` | `200` · `{"version":{"rule_site_version_id":22,"status":"draft"},"site_settings":{"timeout_seconds":15}}`。用服务端返回值更新设置表单。 |
| 修改页面 URL | `PATCH /pages/72`，请求体 `{"page_url":"https://bank.example/deposits/rates"}` | `200` · `{"rule_page_id":72,"page_url":"https://bank.example/deposits/rates","change_type":"updated"}`。更新页面摘要。 |
| 修改数据项选择器 | `PATCH /data-items/83`，请求体 `{"selector":"#demand-deposit-rate-new"}` | `200` · `{"rule_data_item_id":83,"selector":"#demand-deposit-rate-new","change_type":"updated"}`。刷新对应数据项。 |
| 删除另一个数据项（按需） | `DELETE /data-items/84`，无请求体 | `204`，响应体为空。把该数据项从编辑列表移除。 |
| 删除另一个页面（按需） | `DELETE /pages/73`，无请求体 | `204`，响应体为空。页面及其下属数据项从编辑列表移除。 |
| 提交修改 | `POST /versions/22/submit`，无请求体 | `200` · `{"rule_site_version_id":22,"status":"pending"}`。更新版本摘要，等待 Checker 审批。 |

如果 Maker 想临时停采整个站点，可在同一草稿上调用 `PATCH /versions/22`，传 `{"is_enabled":false}`，随后提交审批。获批后，站点列表中该站点的 `approved_version.is_enabled` 为 `false`。

如果保存或删除返回 `409 version_not_editable`，刷新版本列表并结束编辑状态。若版本已被驳回，Maker 可基于当前获批版本创建新草稿并重新提交。

## 旅程三 · Checker 审查配置并作出决定

Checker 从待审列表打开一个已提交版本，按站点设置、页面和数据项查看配置差异，再决定批准或驳回。审批界面只使用审批接口返回的配置差异和提交信息。

| 用户操作 | 调用示例 | 返回和界面处理 |
| --- | --- | --- |
| 打开待审列表 | `GET /reviews?status=pending&page=1&page_size=50` | `200` · `{"items":[{"rule_site_version_id":22,"status":"pending","maker_staff_name":"张三"}],"page":1,"page_size":50,"total":1}`。展示站点、提交人和提交时间。 |
| 查看详情 | `GET /reviews/22` | `200`，返回 `version` 和 `changes`。按条目类型及业务键展示修改前后值，新增和删除分别表现为 `before` 或 `after` 为空。完整返回可以包含多个配置差异，下面示例只显示一个数据项。 |
| 批准 | `POST /reviews/22/decision`，请求体 `{"decision":"approve","comment":"已核对选择器及数据类型。"}` | `200` · `{"rule_site_version_id":22,"status":"approved","checker_staff_name":"李四"}`。从待审列表移除该记录。站点列表刷新后显示获批版本 `22`。 |
| 驳回（与批准二选一） | `POST /reviews/22/decision`，请求体 `{"decision":"reject","comment":"请检查页面 URL。"}` | `200` · `{"rule_site_version_id":22,"status":"rejected","review_comment":"请检查页面 URL。"}`。从待审列表移除该记录，Maker 可从版本列表查看驳回意见。 |

以下响应展示数据项的选择器变更。

```json
{
  "version": {
    "rule_site_version_id": 22,
    "base_rule_site_version_id": 21,
    "status": "pending",
    "maker_staff_id": "45671234",
    "maker_staff_name": "张三"
  },
  "changes": [
    {
      "resource_type": "data_item",
      "operation": "updated",
      "page_key": "deposit_rates",
      "data_item_key": "demand_deposit_rate",
      "before": { "selector": "#demand-deposit-rate" },
      "after": { "selector": "#demand-deposit-rate-new" }
    }
  ]
}
```

- `403 self_review_forbidden` 表示当前账号是提交者。界面已知当前员工编号时，可对自己的待审记录禁用决策按钮。
- `409 version_not_pending` 表示该记录已被处理。刷新详情和待审列表，以服务端返回的状态为准。
- `409 stale_base_version` 表示提交依据的版本已经过期。提示需由 Maker 基于当前获批版本重新提交，并刷新详情。这个待审版本仍可能留在列表中，不能直接批准。

## 旅程四 · 查看批次结果并下载 CSV

拥有结果查看权限的用户打开结果页，选择站点批次并分页浏览数据，也可以下载同一站点批次的完整 CSV。列表每行对应一个已发布的站点文件。同一批次时间可对应多个站点，界面可用文件名区分。首次进入时可默认选中列表第一项。

| 用户操作 | 调用示例 | 返回和界面处理 |
| --- | --- | --- |
| 打开结果页 | `GET /results/batches?page=1&page_size=50` | `200` · `{"items":[{"batch_key":"example_bank_20261209T010000Z","scheduled_at":"2026-12-09T01:00:00Z","csv_filename":"example_bank_20261209T010000Z.csv"}],"page":1,"page_size":50,"total":1}`。用 `scheduled_at` 展示批次时间，用含站点键的 `batch_key` 发起后续请求。 |
| 加载批次结果 | `GET /results/batches/example_bank_20261209T010000Z/rows?page=1&page_size=50` | `200`，返回该批次的分页数据。表格可展示站点、页面、数据项、转换值、状态和错误信息。切换批次时将页码重置为 `1`。 |
| 下载完整 CSV | `GET /results/batches/example_bank_20261209T010000Z/csv` | `200` · `Content-Type: text/csv; charset=utf-8`。使用 `Content-Disposition` 提供的文件名保存下载内容。 |

以下响应展示一条采集成功的利率记录。

```json
{
  "batch_key": "example_bank_20261209T010000Z",
  "scheduled_at": "2026-12-09T01:00:00Z",
  "items": [
    {
      "scheduled_at": "2026-12-09T01:00:00Z",
      "fetched_at": "2026-12-09T01:00:04Z",
      "site_key": "example_bank",
      "site_name": "示例银行",
      "page_name": "人民币存款挂牌利率",
      "page_url": "https://bank.example/rates",
      "data_item_key": "demand_deposit_rate",
      "data_item_name": "活期存款利率",
      "data_type": "percent",
      "raw_value": "1.25%",
      "normalized_value": "0.0125",
      "rule_site_version_id": 21,
      "status": "succeeded",
      "error_message": null
    }
  ],
  "page": 1,
  "page_size": 50,
  "total": 1
}
```

同一批次的下载接口返回 CSV 正文和文件名。

```http
HTTP/1.1 200 OK
Content-Type: text/csv; charset=utf-8
Content-Disposition: attachment; filename="example_bank_20261209T010000Z.csv"

scheduled_at,fetched_at,site_key,site_name,page_name,page_url,data_item_key,data_item_name,data_type,raw_value,normalized_value,rule_site_version_id,status,error_message
2026-12-09T01:00:00Z,2026-12-09T01:00:04Z,example_bank,示例银行,人民币存款挂牌利率,https://bank.example/rates,demand_deposit_rate,活期存款利率,percent,1.25%,0.0125,21,succeeded,
```

- `items: []` 表示当前列表或批次没有可显示的数据。批次 CSV 只有表头时，仍可下载该文件。
- 单条数据采集失败时，结果接口仍可返回 `200`。保留失败行，用 `status` 与 `error_message` 展示原因。金额形式的小数和百分比转换值按 API 返回的字符串使用。
- 收到 `404 batch_not_found` 时提示批次文件不可用并刷新批次列表。收到 `403 forbidden` 时使用权限提示。处理下载响应时先判断 HTTP 状态，成功时读取文件，失败时读取 JSON 错误。
