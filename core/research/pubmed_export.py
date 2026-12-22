"""MEDLINE fields recovered from the stored PubMed XML, without another search."""
import xml.etree.ElementTree as ET
from .metadata import text


def source_fields(raw):
    if not raw.get('xml'):
        return {}
    root = ET.fromstring(raw['xml'])
    citation = root.find('MedlineCitation')
    if citation is None:
        return {}  # Books retain the existing bibliography mapping.
    article = citation.find('Article')
    if article is None:
        return {}
    result = {}

    def add(tag, value):
        if value:
            result.setdefault(tag, []).append(value)

    def collect(tag, node, path):
        for item in node.findall(path):
            add(tag, ''.join(item.itertext()).strip())

    add('OWN', citation.get('Owner'))
    add('STAT', citation.get('Status'))
    add('PUBM', article.get('PubModel'))
    for tag, path in [('DCOM', 'DateCompleted'), ('LR', 'DateRevised')]:
        date = citation.find(path)
        if date is not None:
            add(tag, ''.join(text(date, part).zfill(2) for part in ('Year', 'Month', 'Day')))
    for tag, path in [('PT', 'PublicationTypeList/PublicationType'), ('LA', 'Language'),
                      ('TT', 'VernacularTitle'), ('TA', 'Journal/ISOAbbreviation'),
                      ('COIS', 'CoiStatement')]:
        collect(tag, article, path)
    for tag, path in [('PL', 'MedlineJournalInfo/Country'), ('JID', 'MedlineJournalInfo/NlmUniqueID'),
                      ('SB', 'CitationSubset'), ('OT', 'KeywordList/Keyword'), ('COIS', 'CoiStatement')]:
        collect(tag, citation, path)
    for issn in article.findall('Journal/ISSN'):
        add('IS', f"{''.join(issn.itertext())} ({issn.get('IssnType')})" if issn.get('IssnType') else ''.join(issn.itertext()))
    for author in article.findall('AuthorList/Author'):
        last, given, initials, suffix = (text(author, key) for key in ('LastName', 'ForeName', 'Initials', 'Suffix'))
        if text(author, 'CollectiveName'):
            add('CN', text(author, 'CollectiveName'))
        else:
            add('FAU', ', '.join(filter(None, [last, given or initials])) + (f', {suffix}' if suffix else ''))
            add('AU', ' '.join(filter(None, [last, initials, suffix])))
        collect('AD', author, 'AffiliationInfo/Affiliation')
        for identifier in author.findall('Identifier'):
            add('AUID', f"{identifier.get('Source', '')}: {''.join(identifier.itertext())}")
    for heading in citation.findall('MeshHeadingList/MeshHeading'):
        descriptor = heading.find('DescriptorName')
        if descriptor is None:
            continue
        value = ('*' if descriptor.get('MajorTopicYN') == 'Y' else '') + ''.join(descriptor.itertext())
        for qualifier in heading.findall('QualifierName'):
            value += '/' + ('*' if qualifier.get('MajorTopicYN') == 'Y' else '') + ''.join(qualifier.itertext())
        add('MH', value)
    for chemical in citation.findall('ChemicalList/Chemical'):
        add('RN', f"{text(chemical, 'RegistryNumber')} ({text(chemical, 'NameOfSubstance')})")
    for grant in article.findall('GrantList/Grant'):
        add('GR', '/'.join(filter(None, [text(grant, key) for key in ('GrantID', 'Acronym', 'Agency', 'Country')])))
    for bank in article.findall('DataBankList/DataBank'):
        for accession in bank.findall('AccessionNumberList/AccessionNumber'):
            add('SI', f"{text(bank, 'DataBankName')}/{accession.text or ''}")
    for tag, path in [('AID', 'ELocationID')]:
        for item in article.findall(path):
            if item.get('ValidYN') != 'N':
                add(tag, f"{''.join(item.itertext())} [{item.get('EIdType', '')}]")
    for identifier in root.findall('PubmedData/ArticleIdList/ArticleId'):
        kind = identifier.get('IdType', '')
        if kind in ('doi', 'pii'):
            add('AID', f"{''.join(identifier.itertext())} [{kind}]")
    add('PST', text(root, 'PubmedData/PublicationStatus'))
    for date in root.findall('PubmedData/History/PubMedPubDate'):
        value = '/'.join(text(date, part).zfill(2) for part in ('Year', 'Month', 'Day'))
        value += ' ' + ':'.join((text(date, part) or '0').zfill(2) for part in ('Hour', 'Minute'))
        add('PHST', f"{value} [{date.get('PubStatus', '')}]")
    copyright = text(article, 'Abstract/CopyrightInformation')
    add('CI', copyright)
    return result
