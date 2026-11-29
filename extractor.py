"""Extract reviewable facts from a lawyer's DOCX, text PDF, or pasted text.

This module deliberately extracts candidates instead of inventing or publishing facts.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass


HEADINGS = {
    "education": ("教育背景", "教育经历", "学历", "教育", "education"),
    "experience": ("工作经历", "执业经历", "职业经历", "工作经验", "experience"),
    "practice": ("业务领域", "专业领域", "专业方向", "擅长领域", "业务方向", "practice areas"),
    "case": ("典型案例", "代表案例", "代理案例", "代理案件", "诉讼案例", "仲裁案例", "项目经验", "项目业绩", "代表项目", "业绩案例", "部分案例", "典型项目", "精选案例", "重大案例", "法律服务案例", "顾问案例", "代理业绩"),
    "client": ("主要客户", "代表客户", "服务客户", "客户名单", "主要服务客户", "代理公司", "服务企业", "代表企业", "行业客户", "服务过的客户", "服务单位", "顾问单位", "客户单位", "部分客户", "顾问企业", "客户及项目"),
    "achievement": ("代表业绩", "代表成果", "主要业绩", "荣誉", "奖项", "发表文章", "论文", "著作", "publications"),
    "summary": ("个人简介", "个人介绍", "专业简介", "自我介绍", "个人概况", "profile", "summary"),
}
ROLE_WORDS = ("合伙人", "高级合伙人", "权益合伙人", "律师", "顾问", "主任", "资深律师", "执业律师")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d[-\s]?\d{4}[-\s]?\d{4}(?!\d)|(?<!\d)(?:0\d{2,3}[-\s]?)?\d{7,8}(?!\d)")
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PRIVATE_RE = re.compile(r"身份证|身份证号|生日|出生日期|家庭住址|户籍|私人电话", re.I)
CASE_RE = re.compile(r"客户|委托人|案号|涉案|案件|仲裁|诉讼|交易金额|标的|胜诉|败诉|亿元|万元")
NAME_LABEL_RE = re.compile(r"^(?:姓名|律师姓名)\s*[:：]\s*(.{2,20})$")
ROLE_LABEL_RE = re.compile(r"^(?:职务|职位|执业身份)\s*[:：]\s*(.{2,40})$")


@dataclass
class Line:
    text: str
    source: str


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip(" •●·-—\t")


def read_docx(data: bytes) -> list[Line]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    lines: list[Line] = []
    paragraph_no = table_no = 0
    for block in doc.element.body.iterchildren():
        if block.tag == qn("w:p"):
            paragraph_no += 1
            value = _clean(Paragraph(block, doc).text)
            if value:
                lines.append(Line(value, f"第 {paragraph_no} 段"))
        elif block.tag == qn("w:tbl"):
            table_no += 1
            table = Table(block, doc)
            for row_no, row in enumerate(table.rows, 1):
                values = [_clean(cell.text) for cell in row.cells]
                if len(values) == 2 and values[0] in {"姓名", "律师姓名", "职务", "职位", "执业身份", "电话", "手机", "邮箱", "电子邮箱"} and values[1]:
                    lines.append(Line(f"{values[0]}：{values[1]}", f"表 {table_no} · 行 {row_no}"))
                    continue
                for col_no, value in enumerate(values, 1):
                    if value:
                        lines.append(Line(value, f"表 {table_no} · 行 {row_no} · 列 {col_no}"))
    return lines


def read_pdf(data: bytes) -> list[Line]:
    import fitz

    lines: list[Line] = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page_no, page in enumerate(doc, 1):
            for line_no, raw in enumerate(page.get_text("text").splitlines(), 1):
                value = _clean(raw)
                if value:
                    lines.append(Line(value, f"第 {page_no} 页 · 第 {line_no} 行"))
    return lines


def read_text(text: str) -> list[Line]:
    return [Line(value, f"第 {i} 行") for i, raw in enumerate(text.splitlines(), 1) if (value := _clean(raw))]


def _heading(text: str) -> str | None:
    key = re.sub(r"[\s:：/｜|—-]", "", text).lower()
    for category, labels in HEADINGS.items():
        if any(key == re.sub(r"\s+", "", label).lower() for label in labels):
            return category
    if len(key) <= 40:
        for label in HEADINGS["client"]:
            if re.sub(r"\s+", "", label).lower() in key:
                return "client"
        for label in HEADINGS["case"]:
            if re.sub(r"\s+", "", label).lower() in key:
                return "case"
    return None


def _inline_heading(text: str) -> tuple[str, str] | None:
    for category, labels in HEADINGS.items():
        for label in labels:
            match = re.match(rf"^{re.escape(label)}\s*[:：]\s*(.+)$", text, re.I)
            if match:
                return category, match.group(1).strip()
    return None


def _guess_name(lines: list[Line]) -> tuple[str, str] | None:
    for line in lines:
        match = NAME_LABEL_RE.match(line.text)
        if match:
            return match.group(1).strip(), line.source
    for line in lines[:5]:
        value = re.sub(r"\s+", "", line.text)
        if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", value) and value not in {"个人简历", "律师简历", "基本信息"}:
            return value, line.source
    return None


def extract(lines: list[Line]) -> dict:
    if not lines or sum(len(line.text) for line in lines) < 20:
        raise ValueError("未读到足够的文字。若是扫描版 PDF，请先转换为可复制文字的文件，或使用粘贴文本入口")

    items: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(category: str, label: str, value: str, source: str, sensitive: bool = False):
        value = value.strip()
        if not value or (category, value) in seen:
            return
        seen.add((category, value))
        items.append({
            "id": f"f{len(items)+1}", "category": category, "label": label,
            "value": value[:700], "original": value[:700], "source": source, "sensitive": sensitive,
            "status": "pending", "visibility": "omit" if category in ("achievement", "case", "client") else None,
        })

    name = _guess_name(lines)
    if name:
        add("identity", "姓名", name[0], name[1])

    section: str | None = None
    for line_index, line in enumerate(lines):
        text = line.text
        heading = _heading(text)
        if heading:
            section = heading
            continue
        inline = _inline_heading(text)
        if inline:
            section, text = inline
        if NAME_LABEL_RE.match(text):
            continue
        if PRIVATE_RE.search(text):
            add("private", "不建议公开", text, line.source, True)
            continue
        email = EMAIL_RE.search(text)
        if email:
            add("contact", "邮箱", email.group(0), line.source)
        phone = PHONE_RE.search(text)
        if phone and ("电话" in text or "手机" in text or "联系" in text or len(text) < 35):
            add("contact", "电话", re.sub(r"\s+", "", phone.group(0)), line.source)
        role = ROLE_LABEL_RE.match(text)
        if role:
            add("identity", "职务", role.group(1), line.source)
            continue
        if section is None and line_index < 14 and any(role in text for role in ROLE_WORDS) and len(text) < 48:
            add("identity", "职务", text, line.source)
            continue
        if section in ("education", "experience", "practice", "achievement", "case", "client", "summary"):
            if email or phone:
                continue
            label = {"education": "教育", "experience": "经历", "practice": "业务", "achievement": "成果", "case": "典型案例", "client": "服务客户", "summary": "简介"}[section]
            add(section, label, text, line.source, section in ("achievement", "case", "client") or bool(CASE_RE.search(text)))
        elif CASE_RE.search(text) and len(text) > 20:
            add("achievement", "可能涉及客户或案件", text, line.source, True)

    return {
        "items": items,
        "stats": {"lines": len(lines), "candidates": len(items), "sensitive": sum(i["sensitive"] for i in items)},
        "note": "采用文档文字提取与规则整理；所有候选内容须由律师逐项确认。当前演示未调用 AI 模型。",
    }
