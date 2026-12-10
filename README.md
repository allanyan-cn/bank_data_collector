# 银行公开信息采集引擎

引擎读取指定目录中的站点 YAML，通过 XPath 或 CSS 从静态 HTML 提取数据，并为每个已启用的站点输出一个 UTF-8 CSV。CSV 字段与 [API 开发说明](./doc/api-design.md) 的结果表格一致。

## 运行

在项目根目录使用已安装 `requests`、`PyYAML` 和 `parsel` 的虚拟环境。

```sh
.venv/bin/python -m crawler \
  --config-dir rules \
  --output-dir data
```

外部调度器按所需时点调用上述命令，每次调用执行一次采集。默认目录分别为 `rules` 和 `data`。文件名格式为 `{site_key}_YYYYMMDDTHHMMSSZ.csv`，例如 `citibank_hk_20261209T010000Z.csv`。同一次运行的各站点文件共用脚本实际启动的 UTC 时间，CSV 的 `scheduled_at` 列记录该时间。

## 配置站点规则

每个文件描述一个站点。引擎读取目录当前层级的 `.yaml` 和 `.yml` 文件，按文件名排序。[花旗香港示例](./rules/citibank.yaml) 已启用，默认从官网「儲蓄利率」表中提取港元、美元和人民币的储蓄年利率，每种货币对应一个数据项。

- 站点定义 `site_key`、`site_name`、启停状态和请求设置。`rule_site_version_id` 可填对应的已批准版本编号，独立手写配置可以省略，CSV 中该列为空。
- 页面定义 `page_key`、`page_name`、`page_url` 和 `data_items`。此前示例中的 `url` 也可作为 `page_url` 的字段名。
- 每个数据项要求恰好提取一个值。XPath 表达式直接指定文本或属性。CSS 默认提取节点文本，读取属性时配置 `extract: attribute` 和 `attribute_name`。
- `data_type` 决定固定转换。支持 `text`、`integer`、`decimal`、`date` 和 `percent`。日期使用 `YYYY-MM-DD`，百分比按比例导出，例如 `1.25%` → `0.0125`。

同一站点的相同 URL 共用请求和解析结果。访问遵循站点 `robots.txt` 和请求间隔，遇到限流会遵守 `Retry-After`。超过 60 秒的等待会将该站点剩余页面记为抓取失败，随后继续处理其他站点。

## 验证 CSV

CSV 每行对应一个数据项，保留批次时间、页面实际获取时间、来源、原始值、转换值和结果状态。单个页面或数据项失败时仍会导出失败记录，同批次的其他页面和数据项继续处理。

已有同名站点文件时复用该文件。新文件写完后才以正式文件名发布。命令返回 `0` 表示本次运行已完成，数据项成功与否见 CSV 的 `status` 列。所有站点停用时不生成文件。配置错误或导出失败返回 `1`。
