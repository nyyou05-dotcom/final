"""공고의 핵심 정보와 관심도 분류."""
import re
from datetime import date, datetime
from urllib.parse import urlparse

DATE_RE = re.compile(r"(?<!\d)(?:(?:20\d{2}|\d{2})\s*[.\-/]\s*\d{1,2}\s*[.\-/]\s*\d{1,2}|20\d{6})(?!\d)")
def terms(value):
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    return list(dict.fromkeys(s.strip().casefold() for s in value if s.strip()))

def _searchable_body(body, url):
    if urlparse(url).hostname == "youth.seoul.go.kr" and "/plcyInfo/view.do" in url:
        return "\n".join(line for line in body.splitlines()
                         if line.strip() != "취업상태"
                         and "에 대한 상세내용입니다." not in line
                         and not line.strip().startswith("청년몽땅 AI"))
    return body


def classify(title, body, body_ok, include, exclude, url=""):
    haystack = (title + "\n" + _searchable_body(body, url)).casefold()
    blocked = [x for x in terms(exclude) if x in haystack]
    matched = [x for x in terms(include) if x in haystack]
    if blocked:
        return "숨김", matched
    if not body_ok:
        return ("검토 필요" if matched else "숨김"), matched
    return ("관련" if matched else "숨김"), matched

def _parse_date(value):
    try:
        if re.fullmatch(r"20\d{6}", value):
            return datetime.strptime(value, "%Y%m%d").date()
        parts = re.fullmatch(r"(20\d{2}|\d{2})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})", value)
        if not parts:
            return None
        year, month, day = map(int, parts.groups())
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None

def deadline_from_text(text):
    """신청·접수·모집기간의 종료일 또는 명시된 마감일을 찾는다."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if any(x in line for x in ("마감", "신청기간", "신청 기간", "접수기간", "접수 기간",
                                   "모집기간", "모집 기간", "공고기간", "공고 기간", "제출기한", "제출 기한")):
            section = [line]
            for following in lines[index + 1:index + 7]:
                if re.match(r"^[가-하]\.\s*$", following) or re.match(r"^[^0-9]{2,25}\s*[:：]", following) \
                        or following in ("활동기간", "근로기간", "지원규모", "모집대상", "참여대상",
                                         "신청대상", "지원대상", "주요내용", "신청방법", "서류제출 및 가구원 정보제공 동의 기간"):
                    break
                section.append(following)
            window = " ".join(section)
            if re.search(r"[~∼]\s*(상시모집|상시채용|수시모집|채용시까지)", window):
                return None
            matches = [(match, _parse_date(match.group())) for match in DATE_RE.finditer(window)]
            matches = [(match, parsed) for match, parsed in matches if parsed]
            if matches:
                if len(matches) == 1:
                    partial = re.search(r"[~∼]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})", window[matches[0][0].end():])
                    if partial:
                        start = matches[0][1]
                        try:
                            end = date(start.year, int(partial.group(1)), int(partial.group(2)))
                            return end.replace(year=end.year + 1) if end < start else end
                        except ValueError:
                            pass
                return matches[-1][1]
    return None

def eligibility_from_text(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    primary = ("신청대상", "지원대상", "모집대상", "참여대상", "신청 대상", "지원 대상",
               "모집 대상", "참여 대상", "응시자격", "자격요건", "지원자격", "신청자격",
               "지원 자격", "신청 자격")
    for label in primary:
        for index, line in enumerate(lines):
            clean = line.strip("[]【】 ")
            if not clean.startswith(label):
                continue
            result = clean[len(label):].lstrip(" :：-·")
            if not result and index + 1 < len(lines):
                result = lines[index + 1].lstrip("·•- ")
            if "에 대한 상세내용" in result:
                continue
            if re.match(r"^\d+[.)]?\s*모집분야", result):
                continue
            if label == "지원자격" and result == "경력" and index + 4 < len(lines):
                result = f"경력: {lines[index + 2]} · 학력: {lines[index + 4]}"
            if label == "신청대상" and "신청신분" in lines[index + 1:index + 5]:
                position = lines.index("신청신분", index + 1)
                if position + 1 < len(lines):
                    result += " · " + lines[position + 1]
            if result and result not in ("해당 없음", "없음", "-", "정보", "경력", "학력", ":") \
                    and re.search(r"[가-힣A-Za-z0-9]", result):
                return result[:180]
    for label in ("연령", "학력정보", "학력"):
        for index, line in enumerate(lines):
            if line == label and index + 1 < len(lines):
                result = lines[index + 1]
                if result not in ("정보", "상세정보", "-"):
                    return f"{label}: {result}"[:180]
    return ""

def deadline_status(value, today=None):
    if not value:
        return ""
    today = today or date.today()
    remaining = (date.fromisoformat(value) - today).days
    if remaining < 0:
        return "마감"
    if remaining <= 7:
        return "마감 임박"
    return ""


