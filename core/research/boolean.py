"""Parse group references, never interpolate arbitrary PubMed syntax."""
import re
from .errors import ResearchError


def compile_logic(expression, groups):
    if not isinstance(expression, str) or len(expression) > 1000:
        raise ResearchError('自定义逻辑最多 1000 字符。')
    expression = expression.strip().upper()
    tokens = re.findall(r'G[1-9]\d*|AND\b|OR\b|NOT\b|[()]', expression)
    if not expression or re.sub(r'\s+', '', expression) != ''.join(tokens):
        raise ResearchError('逻辑仅支持 G1、G2 等组编号、AND / OR / NOT 和括号。')
    pos = 0
    used = set()

    def atom():
        nonlocal pos
        if pos >= len(tokens):
            raise ResearchError('逻辑表达式不完整。')
        token = tokens[pos]; pos += 1
        if token == '(':
            result = expr()
            if pos >= len(tokens) or tokens[pos] != ')':
                raise ResearchError('逻辑括号未闭合。')
            pos += 1
            return result
        if token not in groups:
            raise ResearchError(f'引用 {token} 无效：组不存在、未参与检索或缺少词条。')
        used.add(token)
        return groups[token]

    def expr():
        nonlocal pos
        left = atom()
        # PubMed evaluates boolean operators left-to-right; parentheses are explicit.
        while pos < len(tokens) and tokens[pos] in ('AND', 'OR', 'NOT'):
            op = tokens[pos]; pos += 1
            left = f'({left} {op} {atom()})'
        return left

    result = expr()
    if pos != len(tokens):
        raise ResearchError('逻辑中缺少运算符或存在多余括号。')
    if used != set(groups):
        raise ResearchError('有参与检索的概念组未写入逻辑，请补充引用或取消该组的参与勾选。')
    return result
