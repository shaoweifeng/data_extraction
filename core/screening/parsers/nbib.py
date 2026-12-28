"""PubMed NBIB/Medline reference parser."""

import os
from typing import Dict, Iterator

from core.screening.abstracts import first_abstract
from .enw import _detect_text_encoding


def parse_nbib(file_path: str) -> Iterator[Dict]:
    """
    解析NBIB/Medline格式文献（PubMed导出）

    Args:
        file_path: NBIB文件路径

    Returns:
        标准化的文献字典列表
    """
    def get_first(d, keys):
        for k in keys:
            v = d.get(k)
            if v is None:
                continue
            if isinstance(v, list):
                return v[0] if v else None
            if isinstance(v, str) and v.strip():
                return v.strip()
        return None

    def _extract_year(val):
        """从 DP 字段値中只取年份数字，如 '2023 Jan' → '2023'"""
        import re as _re
        if not val:
            return None
        m = _re.search(r'\b(19|20)\d{2}\b', str(val))
        return m.group(0) if m else val.split()[0] if val.split() else None

    def normalize(record, position):
        # 提取作者列表：FAU（全名，如 "Smith, John A"）优先于 AU（缩写，如 "Smith JA"）
        authors = record.get('FAU') or record.get('AU') or []
        if isinstance(authors, str):
            authors = [authors]

        # AID/LID can start with PII; only DOI-tagged values are DOI identifiers.
        identifiers = [value for key in ('AID', 'LID')
                       for value in (record.get(key) if isinstance(record.get(key), list) else [record.get(key)]) if value]
        doi = next((value.replace('[doi]', '').strip() for value in identifiers if '[doi]' in value.lower()), None)
        doi = doi or get_first(record, ['doi'])
        url = get_first(record, ['url', 'URL'])
        if not url:
            pmid = get_first(record, ['PMID'])
            if pmid:
                url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid.split()[0]}"
        corporate = record.get('CN') or []
        if isinstance(corporate, str):
            corporate = [corporate]
        authors = list(authors) + [value for value in corporate if value not in authors]
        keywords = []
        for key in ('OT', 'MH'):
            values = record.get(key) or []
            keywords.extend(values if isinstance(values, list) else [values])
        keywords = list(dict.fromkeys(keywords))

        # 处理 AD（机构地址）：可能是列表（多个机构），全部用 '; ' 拼接
        ad_val = record.get('AD')
        if isinstance(ad_val, list):
            address = '; '.join(v.strip() for v in ad_val if v and v.strip())
        elif isinstance(ad_val, str):
            address = ad_val.strip()
        else:
            address = None

        normalized = {
            'title': get_first(record, ['TI', 'BTI']),
            'authors': authors,
            'journal': get_first(record, ['JT', 'TA']),
            'year': _extract_year(get_first(record, ['YR', 'DP'])),  # 只取年份数字，去掉 Jun/Dec 等月份
            'volume': get_first(record, ['VI']),
            'issue': get_first(record, ['IP']),
            'page': get_first(record, ['PG']),
            'date': get_first(record, ['DP', 'EDAT']),
            'reference_type': get_first(record, ['PT']),
            'doi': doi,
            'pmid': get_first(record, ['PMID']),
            'pmcid': get_first(record, ['PMC', 'PMCID']),  # PMC 是实际标签名称
            'isbn': get_first(record, ['ISBN']),
            'issn': get_first(record, ['IS']),
            'abstract': first_abstract(record.get('AB'), record.get('OAB')),
            'url': url,
            'address': address,
            'keywords': keywords,
            'language': get_first(record, ['LA']),
            'publisher': get_first(record, ['PB']),
            'database': 'PubMed',
            'organization': get_first(record, ['CN']),
            'source_identifier': get_first(record, ['PMID']),
            'source_file': os.path.basename(file_path),
            'source_position': position,
            'source_type': 'NBIB'
        }
        normalized['_raw_metadata'] = record
        return normalized

    current_record = {}
    current_key = None
    current_value = []
    record_position = 0

    def flush_field():
        nonlocal current_key, current_value
        if not current_key:
            return
        value = ' '.join(current_value).strip()
        if value:
            existing = current_record.get(current_key)
            if existing is None:
                current_record[current_key] = value
            elif isinstance(existing, list):
                existing.append(value)
            else:
                current_record[current_key] = [existing, value]
        current_key = None
        current_value = []

    def take_record():
        nonlocal current_record, record_position
        flush_field()
        if not current_record:
            return None
        record_position += 1
        normalized = normalize(current_record, record_position)
        current_record = {}
        return normalized

    # 单遍逐行解析：不再 readlines()，也不同时保留 lines、records
    # 和 parsed_entries 三份数据。
    encoding = _detect_text_encoding(file_path)
    with open(file_path, 'r', encoding=encoding, errors='strict') as source:
        for raw_line in source:
            line = raw_line.rstrip('\r\n')
            if not line.strip():
                continue

            if line[:4] == '    ' and current_key:
                current_value.append(line.strip())
                continue

            if '-' not in line[:5]:
                continue

            tag, value = line.split('-', 1)
            tag = tag.strip()
            value = value.strip()
            flush_field()
            if tag == 'PMID' and current_record:
                record = take_record()
                if record is not None:
                    yield record
            current_key = tag
            current_value = [value] if value else []

    record = take_record()
    if record is not None:
        yield record
