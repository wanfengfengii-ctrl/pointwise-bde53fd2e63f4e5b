from dataclasses import dataclass

from sources.ranges import BeatRange, validate_source_range


@dataclass(frozen=True)
class SourceCredit:
    speaker: str
    archive: str
    reference: str


@dataclass(frozen=True)
class NamedExcerpt:
    name: str
    span: BeatRange


def validate_credits(
    credit: SourceCredit, excerpts: tuple[NamedExcerpt, ...], beat_count: int
) -> None:
    for text in (credit.speaker, credit.archive, credit.reference):
        if not isinstance(text, str) or not text.strip():
            raise ValueError('讲述者、保管处和出处编号均须填写')
    for excerpt in excerpts:
        if not isinstance(excerpt.name, str) or not excerpt.name.strip():
            raise ValueError('录段名称不能为空')
        validate_source_range(excerpt.span, beat_count)


def source_credit_at(
    credit: SourceCredit, excerpts: tuple[NamedExcerpt, ...], beat: int
) -> tuple[SourceCredit, tuple[str, ...]]:
    names = tuple(excerpt.name for excerpt in excerpts if excerpt.span.contains(beat))
    return credit, names
