# 银行公开信息采集 API 开发说明

适用范围为首版规则配置、Maker/Checker 审批，以及从已发布 CSV 查询采集结果。表结构见 [database.dbml](./database.dbml)。

## 通用约定

- 以下路径统一加前缀 `/api/v1`。请求和响应使用 UTF-8 JSON，CSV 下载除外。POST 和 PATCH 的 JSON 请求使用 `Content-Type: application/json`。
- 路径中的数据库标识为正整数。员工编号始终为 8 位数字字符串。时间为 UTC ISO 8601，例如 `2026-12-09T01:00:00Z`。API 中的启停标志为布尔值。
- 分页参数 `page` 从 1 开始，默认 1。`page_size` 默认 50，范围 1 到 200。分页响应为 `{"items":[],"page":1,"page_size":50,"total":0}`，其中 `total` 是过滤后的总数。超出末页返回空的 `items`。
- PATCH 只更新请求体出现的字段。可空字段传 `null` 表示清空，必填字段传 `null` 返回 `422`。未知字段、空 PATCH 以及格式错误的参数返回 `422 invalid_request`。提供了字段但值无变化时返回当前记录，保留原变更信息。
- 认证层提供 `staff_id`、`staff_name` 和 AD 组标识。服务端通过 `ad_group_role_mappings` 解析角色。结果查看权限独立授予。所有写入人、操作时间和状态均由服务端填充。
- 接口收到写入请求时，在写事务内核对归属与状态。只有 Maker 本人的 `draft` 可以修改。其他 Maker 的草稿按 `404 not_found` 处理。已提交版本的配置固定。
- 以下 HTTP 示例使用测试主机，默认调用者已通过认证。示例数据按接口独立展示。下面各接口列出业务错误。全局适用 `401 unauthenticated`、`403 forbidden` 和 `422 invalid_request`。

### 统一错误格式

```json
{
  "code": "stale_base_version",
  "message": "该站点已有较新的获批版本，请基于当前版本重新提交。",
  "details": {
    "base_rule_site_version_id": 17,
    "current_rule_site_version_id": 19
  }
}
```

服务端始终返回 `code` 和 `message`。`details` 为可选对象。整版校验失败时，`details.errors` 为错误数组，每条包含 `field`、`code`、`message`。`field` 用业务键定位页面或数据项，例如 `pages.deposit_rates.data_items.demand_deposit_rate.selector`。响应中的错误信息应适合前端直接展示。

## 共享对象和字段

### 站点设置 `SiteSettings`

| 字段 | 类型 | 规则 |
| --- | --- | --- |
| `site_name` | 字符串 | 必填，去除首尾空白后非空。显示名称随版本保存。 |
| `is_enabled` | 布尔值 | 首次配置可省略，默认 `true`。启停随规则版本审批生效。 |
| `user_agent` | 字符串 | 必填，非空。标识采集客户端。 |
| `accept_header`、`accept_language` | 字符串或空值 | 可选，默认 `null`，为空时省略对应请求头。 |
| `timeout_seconds` | 整数 | 必填，大于 0。 |
| `min_interval_seconds` | 数字 | 必填，大于等于 0。同一站点请求之间的最小间隔。 |
| `max_retries` | 整数 | 必填，大于等于 0，单位为重试次数。 |

### 版本摘要 `VersionSummary`

包含 `rule_site_version_id`、`site_id`、`version_no`、`base_rule_site_version_id`、`site_name`、`is_enabled`、`status`、`maker_staff_id`、`maker_staff_name`、`created_at`、`submitted_at`、`checker_staff_id`、`checker_staff_name`、`reviewed_at` 和 `review_comment`。未发生的提交、审批字段为 `null`。`status` 取 `draft`、`pending`、`approved`、`rejected` 或 `archived`。

### 页面对象 `RulePage`

包含 `rule_page_id`、`rule_site_version_id`、`page_key`、`page_name`、`page_url` 和下述四个变更字段。页面名称非空，URL 为绝对 HTTP 或 HTTPS URL，前端显示时以其为来源地址。

### 数据项对象 `RuleDataItem`

包含 `rule_data_item_id`、`rule_page_id`、`data_item_key`、`data_item_name`、`selector_type`、`selector`、`extract`、`attribute_name`、`data_type` 和四个变更字段。

| 字段 | 规则 |
| --- | --- |
| `data_item_key` | 在同一页面内唯一。和 `page_key` 一样，创建后作为跨版本比对的稳定业务键。 |
| `data_item_name` | 字符串，去除首尾空白后非空。 |
| `selector_type`、`selector` | 类型为 `xpath` 或 `css`，表达式非空，应能通过对应解析器的语法校验。 |
| `extract`、`attribute_name` | XPath 由表达式指定文本或属性，这两个字段为空。CSS 可指定 `text` 或 `attribute`，省略 `extract` 时默认 `text`。取属性时必须提供非空的 `attribute_name`。 |
| `data_type` | `text`、`integer`、`decimal`、`date` 或 `percent`。引擎按目标类型执行固定转换。 |

页面和数据项的变更字段为 `change_type`、`changed_by_staff_id`、`changed_by_staff_name` 和 `changed_at`。`change_type` 取 `created`、`updated` 或 `deleted`。相同配置复制到新草稿时沿用这些值。实际编辑时记录本次操作者和时间。

`site_key`、`page_key` 和 `data_item_key` 使用以小写英文字母或数字开头、其后可含小写英文字母、数字、下划线及连字符的字符串。页面键在同一规则版本内唯一。数据项键在同一规则页面内唯一。

## 站点和规则编辑

### 01. `GET /sites`

列出站点和当前生效版本，供配置首页选择站点。

- **权限** Maker。
- **参数** 使用通用分页参数。
- **处理** 按 `site_id` 升序返回站点。每个站点关联其唯一的 `approved` 版本，停用的站点仍显示。
- **成功** `200` 分页对象。每项包含 `site_id`、`site_key` 和 `approved_version`。后者为 `{"rule_site_version_id":19,"site_name":"示例银行","is_enabled":true}`，首次批准前为 `null`。
- **错误** `422 invalid_request` 用于非法分页参数。

#### 请求示例

```http
GET /api/v1/sites?page=1&page_size=50 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "items": [
    {
      "site_id": 1,
      "site_key": "example_bank",
      "approved_version": {
        "rule_site_version_id": 19,
        "site_name": "示例银行",
        "is_enabled": true
      }
    }
  ],
  "page": 1,
  "page_size": 50,
  "total": 1
}
```

#### 失败响应示例

将请求中的 `page` 改为 `0`。

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/json

{
  "code": "invalid_request",
  "message": "页码必须从 1 开始。",
  "details": {
    "field": "page"
  }
}
```

### 02. `POST /sites`

登记一个站点，供 Maker 随后创建规则草稿。

- **权限** Maker。
- **请求体** `{"site_key":"example_bank"}`。
- **处理** 校验并插入站点。本接口只登记站点身份，草稿通过接口 04 创建。
- **成功** `201`，返回 `{"site_id":1,"site_key":"example_bank"}`。
- **错误** `409 duplicate_site_key` 用于站点键重复。

#### 请求示例

```http
POST /api/v1/sites HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "site_key": "example_bank"
}
```

#### 成功响应示例

```http
HTTP/1.1 201 Created
Content-Type: application/json

{
  "site_id": 1,
  "site_key": "example_bank"
}
```

#### 失败响应示例

重复提交已经存在的 `site_key`。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "duplicate_site_key",
  "message": "站点标识已存在。",
  "details": {
    "site_key": "example_bank"
  }
}
```

### 03. `GET /sites/{site_id}/versions`

查看一个站点的版本摘要、待审记录和审批历史。

- **权限** Maker。草稿列表仅包含本人草稿。已提交版本返回审批摘要。
- **参数** 路径 `site_id`。查询可用通用分页参数及 `status`，其取值同 `VersionSummary.status`。
- **处理** 按 `version_no` 倒序排序，先做可见范围及状态筛选，再分页。
- **成功** `200`，分页对象的 `items` 为 `VersionSummary[]`。
- **错误** `404 not_found` 用于站点不存在，`422 invalid_request` 用于无效状态筛选。

#### 请求示例

```http
GET /api/v1/sites/1/versions?status=pending&page=1&page_size=50 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "items": [
    {
      "rule_site_version_id": 21,
      "site_id": 1,
      "version_no": 3,
      "base_rule_site_version_id": 19,
      "site_name": "示例银行",
      "is_enabled": true,
      "status": "pending",
      "maker_staff_id": "45671234",
      "maker_staff_name": "张三",
      "created_at": "2026-12-09T00:30:00Z",
      "submitted_at": "2026-12-09T00:45:00Z",
      "checker_staff_id": null,
      "checker_staff_name": null,
      "reviewed_at": null,
      "review_comment": null
    }
  ],
  "page": 1,
  "page_size": 50,
  "total": 1
}
```

#### 失败响应示例

将路径中的站点 ID 换成不存在的 `999`。

```http
HTTP/1.1 404 Not Found
Content-Type: application/json

{
  "code": "not_found",
  "message": "站点不存在。"
}
```

### 04. `POST /sites/{site_id}/versions`

为指定站点创建一份可分别编辑页面和数据项的草稿。

- **权限** Maker。
- **参数** 路径 `site_id`。站点已有获批版本时请求体为 `{}`。首次配置的请求体为 `SiteSettings`。
- **处理** 在同一事务中分配站点内的 `version_no`，创建 `draft`，并将当前获批版本设为基础版本。复制站点设置及未删除的页面和数据项，分配新行 ID，并保持业务键和原变更信息。首次配置使用请求体设置，基础版本为 `null`，页面列表为空。
- **成功** `201`，返回 `VersionSummary`。页面和数据项由接口 05 读取。
- **错误** `404 not_found` 用于站点不存在，`422 invalid_request` 用于首次缺少必填设置或请求体格式错误。

#### 请求示例

```http
POST /api/v1/sites/1/versions HTTP/1.1
Host: api.example.test
Content-Type: application/json

{}
```

#### 成功响应示例

```http
HTTP/1.1 201 Created
Content-Type: application/json

{
  "rule_site_version_id": 21,
  "site_id": 1,
  "version_no": 3,
  "base_rule_site_version_id": 19,
  "site_name": "示例银行",
  "is_enabled": true,
  "status": "draft",
  "maker_staff_id": "45671234",
  "maker_staff_name": "张三",
  "created_at": "2026-12-09T00:30:00Z",
  "submitted_at": null,
  "checker_staff_id": null,
  "checker_staff_name": null,
  "reviewed_at": null,
  "review_comment": null
}
```

#### 失败响应示例

首次配置站点时传空对象，缺少必填站点设置。

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/json

{
  "code": "invalid_request",
  "message": "首次创建草稿时必须提供站点名称。",
  "details": {
    "field": "site_name"
  }
}
```

#### 首次配置请求示例

对于还没有获批版本的站点，创建草稿时传入站点设置。成功时同样返回 `201`，其中 `base_rule_site_version_id` 为 `null`。

```http
POST /api/v1/sites/2/versions HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "site_name": "示例银行二",
  "is_enabled": true,
  "user_agent": "BankPublicInfoCollector/1.0",
  "timeout_seconds": 10,
  "min_interval_seconds": 2,
  "max_retries": 1
}
```

### 05. `GET /versions/{rule_site_version_id}`

加载一份草稿的站点设置、页面和数据项。

- **权限** 草稿所属 Maker。
- **参数** 路径 `rule_site_version_id`。无查询参数。
- **处理** 返回草稿可编辑内容。页面按 `page_key` 排序，数据项按 `data_item_key` 排序，过滤标记为 `deleted` 的行。
- **成功** `200`，对象包含 `version`（`VersionSummary`）、`site_settings`（`SiteSettings`）和 `pages`（`RulePage[]`）。每个页面附带 `data_items` 数组。
- **错误** `404 not_found` 用于记录不存在或无权查看该草稿。本人版本已经提交时返回 `409 version_not_editable`，审批摘要可通过接口 03 查询。

#### 请求示例

```http
GET /api/v1/versions/21 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "version": {
    "rule_site_version_id": 21,
    "site_id": 1,
    "version_no": 3,
    "base_rule_site_version_id": 19,
    "site_name": "示例银行",
    "is_enabled": true,
    "status": "draft",
    "maker_staff_id": "45671234",
    "maker_staff_name": "张三",
    "created_at": "2026-12-09T00:30:00Z",
    "submitted_at": null,
    "checker_staff_id": null,
    "checker_staff_name": null,
    "reviewed_at": null,
    "review_comment": null
  },
  "site_settings": {
    "site_name": "示例银行",
    "is_enabled": true,
    "user_agent": "BankPublicInfoCollector/1.0",
    "accept_header": null,
    "accept_language": null,
    "timeout_seconds": 10,
    "min_interval_seconds": 2,
    "max_retries": 1
  },
  "pages": [
    {
      "rule_page_id": 71,
      "rule_site_version_id": 21,
      "page_key": "deposit_rates",
      "page_name": "人民币存款挂牌利率",
      "page_url": "https://bank.example/rates",
      "change_type": "created",
      "changed_by_staff_id": "45671234",
      "changed_by_staff_name": "张三",
      "changed_at": "2026-12-09T00:35:00Z",
      "data_items": [
        {
          "rule_data_item_id": 82,
          "rule_page_id": 71,
          "data_item_key": "demand_deposit_rate",
          "data_item_name": "活期存款利率",
          "selector_type": "css",
          "selector": "#demand-deposit-rate",
          "extract": "text",
          "data_type": "percent",
          "attribute_name": null,
          "change_type": "created",
          "changed_by_staff_id": "45671234",
          "changed_by_staff_name": "张三",
          "changed_at": "2026-12-09T00:37:00Z"
        }
      ]
    }
  ]
}
```

#### 失败响应示例

请求版本 `21` 时，该版本属于当前 Maker，但已经提交。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "version_not_editable",
  "message": "该版本已提交，无法作为草稿读取。"
}
```

### 06. `PATCH /versions/{rule_site_version_id}`

在草稿中保存站点级设置，例如启停、请求头和超时。

- **权限** 草稿所属 Maker。
- **请求体** `SiteSettings` 中要更新的字段，例如 `{"is_enabled":false}`。
- **处理** 校验草稿仍为 `draft`，合并并校验设置，在事务中保存。
- **成功** `200`，返回更新后的 `version` 和 `site_settings`。
- **错误** `404 not_found` 用于记录不存在或不属于当前 Maker，`409 version_not_editable` 用于版本已提交，`422 invalid_request` 用于字段验证失败。

#### 请求示例

```http
PATCH /api/v1/versions/21 HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "is_enabled": false
}
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "version": {
    "rule_site_version_id": 21,
    "site_id": 1,
    "version_no": 3,
    "base_rule_site_version_id": 19,
    "site_name": "示例银行",
    "is_enabled": false,
    "status": "draft",
    "maker_staff_id": "45671234",
    "maker_staff_name": "张三",
    "created_at": "2026-12-09T00:30:00Z",
    "submitted_at": null,
    "checker_staff_id": null,
    "checker_staff_name": null,
    "reviewed_at": null,
    "review_comment": null
  },
  "site_settings": {
    "site_name": "示例银行",
    "is_enabled": false,
    "user_agent": "BankPublicInfoCollector/1.0",
    "accept_header": null,
    "accept_language": null,
    "timeout_seconds": 10,
    "min_interval_seconds": 2,
    "max_retries": 1
  }
}
```

#### 失败响应示例

对已经提交的版本执行相同请求。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "version_not_editable",
  "message": "该版本已提交，无法修改站点设置。"
}
```

### 07. `POST /versions/{rule_site_version_id}/pages`

在站点草稿中登记一个新的来源页面。

- **权限** 草稿所属 Maker。
- **请求体** `{"page_key":"deposit_rates","page_name":"人民币存款挂牌利率","page_url":"https://bank.example/rates"}`。三个字段必填。
- **处理** 校验草稿状态和同版页面键唯一性。插入页面并记录 `created` 及操作信息，新页面的数据项列表为空。
- **成功** `201`，返回 `RulePage`。
- **错误** `404 not_found` 用于版本不可见，`409 version_not_editable` 用于版本已提交，`409 duplicate_page_key` 用于同版页面键已存在。

#### 请求示例

```http
POST /api/v1/versions/21/pages HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "page_key": "deposit_rates",
  "page_name": "人民币存款挂牌利率",
  "page_url": "https://bank.example/rates"
}
```

#### 成功响应示例

```http
HTTP/1.1 201 Created
Content-Type: application/json

{
  "rule_page_id": 71,
  "rule_site_version_id": 21,
  "page_key": "deposit_rates",
  "page_name": "人民币存款挂牌利率",
  "page_url": "https://bank.example/rates",
  "change_type": "created",
  "changed_by_staff_id": "45671234",
  "changed_by_staff_name": "张三",
  "changed_at": "2026-12-09T00:35:00Z"
}
```

#### 失败响应示例

在同一版本再次提交相同的 `page_key`。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "duplicate_page_key",
  "message": "该规则版本已存在同名页面键。",
  "details": {
    "page_key": "deposit_rates"
  }
}
```

### 08. `PATCH /pages/{rule_page_id}`

修改草稿页面的显示名称或来源 URL。

- **权限** 页面所属草稿的 Maker。
- **请求体** 可修改 `page_name`、`page_url`，例如 `{"page_url":"https://bank.example/deposits/rates"}`。
- **处理** 通过页面定位所属版本，校验草稿状态并更新页面字段及操作信息。已有数据项继续关联该页面。
- **成功** `200`，返回更新后的 `RulePage`。
- **错误** `404 not_found` 用于页面不存在、已删除或不可见，`409 version_not_editable` 用于所属版本已提交。传入 `page_key` 返回 `422 invalid_request`。

#### 请求示例

```http
PATCH /api/v1/pages/71 HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "page_url": "https://bank.example/deposits/rates"
}
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "rule_page_id": 71,
  "rule_site_version_id": 21,
  "page_key": "deposit_rates",
  "page_name": "人民币存款挂牌利率",
  "page_url": "https://bank.example/deposits/rates",
  "change_type": "updated",
  "changed_by_staff_id": "45671234",
  "changed_by_staff_name": "张三",
  "changed_at": "2026-12-09T00:40:00Z"
}
```

#### 失败响应示例

将请求路径改为不存在的 `/api/v1/pages/999`。

```http
HTTP/1.1 404 Not Found
Content-Type: application/json

{
  "code": "not_found",
  "message": "页面不存在。"
}
```

### 09. `DELETE /pages/{rule_page_id}`

从草稿移除一个页面及其下属数据项。

- **权限** 页面所属草稿的 Maker。
- **参数** 路径 `rule_page_id`。无请求体。
- **处理** 在同一个事务中删除页面及其下属数据项。若页面或数据项存在于基础版本，则在草稿内保留 `deleted` 记录和删除人及时间。本草稿新增后又删除的行可以直接移除。
- **成功** `204`，响应体为空。
- **错误** `404 not_found` 用于页面不存在、已删除或不可见，`409 version_not_editable` 用于所属版本已提交。

#### 请求示例

```http
DELETE /api/v1/pages/71 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 204 No Content
```

#### 失败响应示例

页面所属版本已经提交，再执行删除请求。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "version_not_editable",
  "message": "该版本已提交，无法删除页面。"
}
```

### 10. `POST /pages/{rule_page_id}/data-items`

为页面新增一个数据项及其提取规则。

- **权限** 页面所属草稿的 Maker。
- **请求体** 数据项的配置字段。名称、键、选择器类型、表达式和目标数据类型必填。
- **处理** 校验页面可编辑、同页数据项键唯一、选择器语法及字段组合。插入记录并填写 `created` 和实际操作信息。
- **成功** `201`，返回 `RuleDataItem`。
- **错误** `404 not_found` 用于页面不存在、已删除或不可见，`409 version_not_editable` 用于版本已提交，`409 duplicate_data_item_key` 用于同页数据项键已存在。选择器语法错误返回 `422 invalid_selector`。

#### 请求示例

```http
POST /api/v1/pages/71/data-items HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "data_item_key": "demand_deposit_rate",
  "data_item_name": "活期存款利率",
  "selector_type": "css",
  "selector": "#demand-deposit-rate",
  "extract": "text",
  "data_type": "percent"
}
```

#### 成功响应示例

```http
HTTP/1.1 201 Created
Content-Type: application/json

{
  "rule_data_item_id": 82,
  "rule_page_id": 71,
  "data_item_key": "demand_deposit_rate",
  "data_item_name": "活期存款利率",
  "selector_type": "css",
  "selector": "#demand-deposit-rate",
  "extract": "text",
  "data_type": "percent",
  "attribute_name": null,
  "change_type": "created",
  "changed_by_staff_id": "45671234",
  "changed_by_staff_name": "张三",
  "changed_at": "2026-12-09T00:37:00Z"
}
```

#### 失败响应示例

将请求中的 CSS 选择器 `selector` 改为语法无效的 `[`。

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/json

{
  "code": "invalid_selector",
  "message": "CSS 选择器语法无效。",
  "details": {
    "field": "selector"
  }
}
```

### 11. `PATCH /data-items/{rule_data_item_id}`

修改现有数据项的名称、选择器或目标数据类型。

- **权限** 数据项所属草稿的 Maker。
- **请求体** 可修改 `data_item_name`、`selector_type`、`selector`、`extract`、`attribute_name` 和 `data_type`。例如改用 XPath 时传 `{"selector_type":"xpath","selector":"//*[@id='demand-deposit-rate']/text()","extract":null,"attribute_name":null}`。
- **处理** 先合并请求和现有配置，再校验合并结果。保存数据项及其操作信息，页面的变更信息沿用原值。
- **成功** `200`，返回更新后的 `RuleDataItem`。
- **错误** `404 not_found` 用于数据项或所属页面不存在、已删除或不可见，`409 version_not_editable` 用于版本已提交。选择器语法错误返回 `422 invalid_selector`，试图修改 `data_item_key` 返回 `422 invalid_request`。

#### 请求示例

```http
PATCH /api/v1/data-items/82 HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "selector_type": "xpath",
  "selector": "//*[@id='demand-deposit-rate']/text()",
  "extract": null,
  "attribute_name": null
}
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "rule_data_item_id": 82,
  "rule_page_id": 71,
  "data_item_key": "demand_deposit_rate",
  "data_item_name": "活期存款利率",
  "selector_type": "xpath",
  "selector": "//*[@id='demand-deposit-rate']/text()",
  "extract": null,
  "data_type": "percent",
  "attribute_name": null,
  "change_type": "updated",
  "changed_by_staff_id": "45671234",
  "changed_by_staff_name": "张三",
  "changed_at": "2026-12-09T00:42:00Z"
}
```

#### 失败响应示例

在请求体中加入只允许在创建时设置的 `data_item_key`。

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/json

{
  "code": "invalid_request",
  "message": "数据项键创建后不可修改。",
  "details": {
    "field": "data_item_key"
  }
}
```

### 12. `DELETE /data-items/{rule_data_item_id}`

从草稿移除一个数据项，供整版提交时审阅。

- **权限** 数据项所属草稿的 Maker。
- **参数** 路径 `rule_data_item_id`。无请求体。
- **处理** 对基础版本已有的数据项保存 `deleted` 记录和删除信息。在本草稿里新增后又删除的行可以直接移除。
- **成功** `204`，响应体为空。
- **错误** `404 not_found` 用于数据项或所属页面不存在、已删除或不可见，`409 version_not_editable` 用于版本已提交。

#### 请求示例

```http
DELETE /api/v1/data-items/82 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 204 No Content
```

#### 失败响应示例

数据项已删除，随后对同一个 ID 再执行一次删除。

```http
HTTP/1.1 404 Not Found
Content-Type: application/json

{
  "code": "not_found",
  "message": "数据项不存在或已删除。"
}
```

## 提交与审批

### 13. `POST /versions/{rule_site_version_id}/submit`

将当前草稿整版提交给 Checker 审批。

- **权限** 草稿所属 Maker。
- **参数** 路径 `rule_site_version_id`。无请求体。
- **处理** 在写事务中校验版本处于 `draft`，验证站点设置、未删除页面及数据项的字段和引用，按该草稿的基础版本计算变更。校验通过后填写 `submitted_at` 并改为 `pending`，固定整版配置。已生效版本继续供定时采集使用。
- **成功** `200`，返回 `VersionSummary`，其中 `status` 为 `pending`。
- **错误** `404 not_found` 用于版本不可见，`409 version_not_editable` 用于已提交版本，`422 rule_validation_failed` 用于整版校验失败。失败时保留草稿。

#### 请求示例

```http
POST /api/v1/versions/21/submit HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "rule_site_version_id": 21,
  "site_id": 1,
  "version_no": 3,
  "base_rule_site_version_id": 19,
  "site_name": "示例银行",
  "is_enabled": true,
  "status": "pending",
  "maker_staff_id": "45671234",
  "maker_staff_name": "张三",
  "created_at": "2026-12-09T00:30:00Z",
  "submitted_at": "2026-12-09T00:45:00Z",
  "checker_staff_id": null,
  "checker_staff_name": null,
  "reviewed_at": null,
  "review_comment": null
}
```

#### 失败响应示例

对已进入 `pending` 的同一版本再次提交。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "version_not_editable",
  "message": "只有草稿状态的版本可以提交。"
}
```

### 14. `GET /reviews?status=pending`

返回 Checker 待处理的站点规则版本。

- **权限** Checker。
- **参数** 使用通用分页参数。`status` 可省略，默认为 `pending`。此列表只支持 `pending`。
- **处理** 查询待审版本，按 `submitted_at` 从早到晚排序，同一时间按 `rule_site_version_id` 升序。Checker 自己提交的版本也可在列表显示，供其了解待审情况。
- **成功** `200`，分页对象的 `items` 为 `VersionSummary[]`。
- **错误** `422 invalid_request` 用于其他状态值或非法分页参数。

#### 请求示例

```http
GET /api/v1/reviews?status=pending&page=1&page_size=50 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "items": [
    {
      "rule_site_version_id": 21,
      "site_id": 1,
      "version_no": 3,
      "base_rule_site_version_id": 19,
      "site_name": "示例银行",
      "is_enabled": true,
      "status": "pending",
      "maker_staff_id": "45671234",
      "maker_staff_name": "张三",
      "created_at": "2026-12-09T00:30:00Z",
      "submitted_at": "2026-12-09T00:45:00Z",
      "checker_staff_id": null,
      "checker_staff_name": null,
      "reviewed_at": null,
      "review_comment": null
    }
  ],
  "page": 1,
  "page_size": 50,
  "total": 1
}
```

#### 失败响应示例

将查询参数 `status` 改为此列表不支持的 `approved`。

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/json

{
  "code": "invalid_request",
  "message": "待审列表只支持 pending 状态。",
  "details": {
    "field": "status"
  }
}
```

### 15. `GET /reviews/{rule_site_version_id}`

查看提交记录和本次修改的配置差异。

- **权限** Checker。
- **参数** 路径 `rule_site_version_id`。无请求体。
- **处理** 读取已提交版本，按 `base_rule_site_version_id` 找到比较基准。首版按空配置比较，页面按 `page_key` 匹配，数据项按页面键和数据项键匹配。仅返回变化的配置字段，过滤采集结果、原始 HTML 和提取样例。
- **成功** `200`，对象包含 `version`（`VersionSummary`）和 `changes` 数组。每条差异包含 `resource_type`（`site_settings`、`page` 或 `data_item`）、`operation`（`created`、`updated` 或 `deleted`）、`page_key`、`data_item_key`、`before` 和 `after`。不适用的键为 `null`。新增时 `before` 为 `null`，删除时 `after` 为 `null`。
- **错误** `404 not_found` 用于版本不存在或仍为草稿。

#### 请求示例

```http
GET /api/v1/reviews/21 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "version": {
    "rule_site_version_id": 21,
    "site_id": 1,
    "version_no": 3,
    "base_rule_site_version_id": 19,
    "site_name": "示例银行",
    "is_enabled": true,
    "status": "pending",
    "maker_staff_id": "45671234",
    "maker_staff_name": "张三",
    "created_at": "2026-12-09T00:30:00Z",
    "submitted_at": "2026-12-09T00:45:00Z",
    "checker_staff_id": null,
    "checker_staff_name": null,
    "reviewed_at": null,
    "review_comment": null
  },
  "changes": [
    {
      "resource_type": "data_item",
      "operation": "updated",
      "page_key": "deposit_rates",
      "data_item_key": "demand_deposit_rate",
      "before": {
        "selector": "#rate-old"
      },
      "after": {
        "selector": "#demand-deposit-rate"
      }
    }
  ]
}
```

#### 失败响应示例

请求的版本仍为草稿，尚未提交审批。

```http
HTTP/1.1 404 Not Found
Content-Type: application/json

{
  "code": "not_found",
  "message": "没有找到已提交的规则版本。"
}
```

### 16. `POST /reviews/{rule_site_version_id}/decision`

批准或驳回待审的站点规则版本。

- **权限** Checker。审批人和提交人的员工编号必须不同。
- **请求体** `{"decision":"approve","comment":"已核对站点设置及提取规则。"}`。`decision` 必填，取 `approve` 或 `reject`。`comment` 可省略。
- **处理** 在写事务中重新读取版本状态。批准时比较基础版本和当前获批版本，若二者相同（含首次批准时均为空），先归档旧版本，再将待审版本置为 `approved` 并记录审批人、时间和意见。驳回只将待审版本置为 `rejected` 并记录审批信息。归档保留原审批记录。
- **成功** `200`，返回更新后的 `VersionSummary`。首次批准前站点无获批版本，批准后唯一的 `approved` 记录即为当前生效版本。
- **错误** `403 self_review_forbidden` 用于自审，`404 not_found` 用于版本不存在，`409 version_not_pending` 用于非待审版本或已作出决定，`409 stale_base_version` 用于批准时发现基础版本已过期。失败时事务回滚。

SQLite 建表时按数据库设计为 `status = 'approved'` 的行建立以 `site_id` 为键的部分唯一索引。发生并发审批时，在同一写事务中核对基础版本并完成归档和批准。

#### 请求示例

```http
POST /api/v1/reviews/21/decision HTTP/1.1
Host: api.example.test
Content-Type: application/json

{
  "decision": "approve",
  "comment": "已核对站点设置及提取规则。"
}
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "rule_site_version_id": 21,
  "site_id": 1,
  "version_no": 3,
  "base_rule_site_version_id": 19,
  "site_name": "示例银行",
  "is_enabled": true,
  "status": "approved",
  "maker_staff_id": "45671234",
  "maker_staff_name": "张三",
  "created_at": "2026-12-09T00:30:00Z",
  "submitted_at": "2026-12-09T00:45:00Z",
  "checker_staff_id": "87654321",
  "checker_staff_name": "李四",
  "reviewed_at": "2026-12-09T00:55:00Z",
  "review_comment": "已核对站点设置及提取规则。"
}
```

#### 失败响应示例

批准时，草稿所依据的版本 `19` 已被另一个获批版本 `20` 替换。

```http
HTTP/1.1 409 Conflict
Content-Type: application/json

{
  "code": "stale_base_version",
  "message": "该站点已有较新的获批版本，请基于当前版本重新提交。",
  "details": {
    "base_rule_site_version_id": 19,
    "current_rule_site_version_id": 20
  }
}
```

## 定时采集与结果查询

外部调度器决定何时调用采集脚本，每次调用执行一次采集。同一次运行按脚本的实际启动时间标识，每个已启用站点分别导出一个文件。采集器先读取每个站点唯一的获批版本，再按该版本的 `is_enabled` 决定是否采集。结果从 CSV 读取，运行记录与采集结果暂不写入 SQLite。

`batch_key` 由 `site_key` 和批次实际启动时间组成，格式为 `{site_key}_YYYYMMDDTHHMMSSZ`，例如 `example_bank_20261209T010000Z`。文件命名为 `{batch_key}.csv`。从右侧解析固定长度的 UTC 时间段，以支持包含下划线的站点键。导出程序完成写入后再发布正式文件。后端严格校验批次键格式和日期，在配置的导出目录按固定文件名定位文件。结果接口只查询已发布的 CSV。

### 17. `GET /results/batches`

列出已发布 CSV 的采集批次。

- **权限** 结果查看权限。
- **参数** 通用分页参数。
- **处理** 从导出目录列出符合命名规则的已发布 CSV，从文件名解析站点键和批次启动时间，按时间倒序分页。同一启动时间内按站点键升序排列。临时文件不计入列表。
- **成功** `200` 分页对象。每项包含 `batch_key`、`scheduled_at` 和 `csv_filename`。还没有导出文件时返回空列表。
- **错误** `422 invalid_request` 用于非法分页参数，`500 export_read_failed` 用于导出目录读取失败。

#### 请求示例

```http
GET /api/v1/results/batches?page=1&page_size=50 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

{
  "items": [
    {
      "batch_key": "example_bank_20261209T010000Z",
      "scheduled_at": "2026-12-09T01:00:00Z",
      "csv_filename": "example_bank_20261209T010000Z.csv"
    }
  ],
  "page": 1,
  "page_size": 50,
  "total": 1
}
```

#### 失败响应示例

将请求中的 `page_size` 改为超过上限的 `201`。

```http
HTTP/1.1 422 Unprocessable Content
Content-Type: application/json

{
  "code": "invalid_request",
  "message": "每页条数必须为 1 到 200。",
  "details": {
    "field": "page_size"
  }
}
```

### 18. `GET /results/batches/{batch_key}/rows`

分页读取一个批次的采集结果，供表格展示。

- **权限** 结果查看权限。
- **参数** 路径 `batch_key`，以及通用分页参数。
- **处理** 读取对应的 UTF-8 CSV，按文件中的行序分页。`total` 为数据行数。日期、百分比、原始值和转换值以字符串返回，保留 CSV 中的文本形式。空的可空字段返回 `null`，空值状态下的空 `raw_value` 保留为空字符串。
- **成功** `200`，返回分页对象并附带 `batch_key` 与 `scheduled_at`。CSV 只有表头时，返回空的 `items`。
- **错误** `422 invalid_request` 用于批次键或分页参数无效，`404 batch_not_found` 用于已发布文件不存在，`500 invalid_export` 用于 CSV 列结构或内容无效，`500 export_read_failed` 用于读取失败。

#### 请求示例

```http
GET /api/v1/results/batches/example_bank_20261209T010000Z/rows?page=1&page_size=50 HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: application/json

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

#### 失败响应示例

批次键格式正确，但对应的 CSV 尚未发布。

```http
HTTP/1.1 404 Not Found
Content-Type: application/json

{
  "code": "batch_not_found",
  "message": "该批次暂无已发布的 CSV。"
}
```

每条结果包含下列列名。路径中的批次键对应列 `scheduled_at` 的实际批次启动时间。

| 列 | 说明 |
| --- | --- |
| `scheduled_at`、`fetched_at` | 批次实际启动时间和页面实际抓取时间。`scheduled_at` 沿用原字段名。无抓取时间时 `fetched_at` 为空。 |
| `site_key`、`site_name`、`page_name`、`page_url` | 来源站点和页面。 |
| `data_item_key`、`data_item_name`、`data_type` | 数据项身份及目标类型。 |
| `raw_value`、`normalized_value` | 原始值及转换值，转换失败时转换值为空。 |
| `rule_site_version_id` | 实际使用的规则版本标识。JSON 响应中为整数。 |
| `status`、`error_message` | 采集状态和错误详情。状态取 `succeeded`、`page_failed`、`no_match`、`multiple_matches`、`empty_value`、`selector_error` 或 `conversion_failed`。失败数据项也保留一行。 |

### 19. `GET /results/batches/{batch_key}/csv`

下载一个站点在指定批次发布的完整原始 CSV。

- **权限** 结果查看权限。
- **参数** 路径 `batch_key`。无查询参数。
- **处理** 用同一批次键定位与表格接口相同的已发布文件，按文件内容下载。
- **成功** `200`，响应头为 `Content-Type: text/csv; charset=utf-8` 和 `Content-Disposition: attachment; filename="example_bank_20261209T010000Z.csv"`（文件名按实际批次替换）。响应体是完整 CSV。
- **错误** `422 invalid_request` 用于批次键无效，`404 batch_not_found` 用于导出文件不存在，`500 export_read_failed` 用于读取失败。

#### 请求示例

```http
GET /api/v1/results/batches/example_bank_20261209T010000Z/csv HTTP/1.1
Host: api.example.test
```

#### 成功响应示例

```http
HTTP/1.1 200 OK
Content-Type: text/csv; charset=utf-8
Content-Disposition: attachment; filename="example_bank_20261209T010000Z.csv"

scheduled_at,fetched_at,site_key,site_name,page_name,page_url,data_item_key,data_item_name,data_type,raw_value,normalized_value,rule_site_version_id,status,error_message
2026-12-09T01:00:00Z,2026-12-09T01:00:04Z,example_bank,示例银行,人民币存款挂牌利率,https://bank.example/rates,demand_deposit_rate,活期存款利率,percent,1.25%,0.0125,21,succeeded,
```

#### 失败响应示例

批次文件存在，但当前用户没有结果查看权限。

```http
HTTP/1.1 403 Forbidden
Content-Type: application/json

{
  "code": "forbidden",
  "message": "当前用户没有采集结果查看权限。"
}
```
