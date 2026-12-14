"""Public lookup outcomes, independent from internal exception details."""
MESSAGES = {
    'title_match': '按题名匹配，请核对文献信息后再绑定。',
    'title_ambiguous': '有多条同名记录，未采用推测的标识符。',
    'source_rate_limited': '来源限流，已暂缓请求，请稍后重试。',
    'source_forbidden': '来源拒绝访问，请检查授权。',
    'source_not_found': '此来源未收录该条目。',
    'network_timeout': '来源响应超时，可稍后重试。',
    'network_failed': '无法连接来源或读取响应，可稍后重试。',
    'dns_failed': '来源域名解析失败或超时。',
    'identifier_missing': '缺少 DOI / PMID，无法精确查找，请手动上传全文。',
    'doi_missing': '缺少 DOI，此来源无法查找。',
    'identifier_mismatch': '来源返回的文献标识符不一致，已忽略。',
    'not_open_access': '此来源没有可用的开放全文。',
    'no_pdf_link': '来源未提供 PDF 链接。',
    'not_found': '未找到全文，可更换来源或手动上传。',
    'candidates_found': '已找到候选全文。',
    'email_not_configured': 'Unpaywall 联系邮箱未配置，已跳过。',
    'already_downloaded': '该 PDF 已下载，请直接确认绑定。',
    'license_not_allowed': '该来源的许可不在平台下载范围内，请查看来源页面或手动上传 PDF。',
    'input_changed': '文献已发生变更，请重新查找。',
    'http_error': '来源暂不可用或访问受限，请稍后重试。',
    'lookup_cancelled': '查找已停止。',
    'request_budget_exceeded': '本次请求额度已用完，可分批重试。',
    'download_budget_exceeded': '本次下载大小额度已用完。',
    'download_validation_failed': 'PDF 校验或提取失败，请手动上传。',
}


def lookup_message(code):
    return MESSAGES.get(code, '来源访问、下载或处理失败，可稍后重试或手动上传。') if code else ''
