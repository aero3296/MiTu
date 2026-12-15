"""离线景点与餐饮兜底补充模块。"""

from app.rag.vector_db import load_guide_chunks
from app.services.fallback_candidates import extract_fallback_candidates

_EXCLUDED_SUFFIXES = ("售票厅", "售票处", "停车场", "游客服务中心")


def _norm_city(city: str) -> str:
    text = city.strip().lower()
    return text[:-1] if len(text) > 2 and text.endswith("市") else text


def _supplement_category(
    destination: str,
    names: list[str],
    count: int,
    category_key: str,
    excluded: tuple[str, ...] = (),
) -> list[str]:
    """保留已有去重实体名称，并用同城本地攻略对应类别补足至目标数量。"""
    if count <= 0:
        return []
    result = list(
        dict.fromkeys(
            n.strip()
            for n in names
            if n.strip() and not (excluded and n.strip().endswith(excluded))
        )
    )
    target = _norm_city(destination) if isinstance(destination, str) else ""
    if len(result) >= count or not target:
        return result[:count]
    docs = [
        f"[来源: {c.get('source') or ''} | 标题: {c.get('title') or ''}]\n{c.get('text') or ''}"
        for c in load_guide_chunks()
        if isinstance(c, dict) and _norm_city(str(c.get("destination") or "")) == target
    ]
    if not docs:
        return result
    seen = set(result)
    for raw in extract_fallback_candidates(docs).get(category_key) or []:
        item = raw.strip() if isinstance(raw, str) else ""
        if item and not (excluded and item.endswith(excluded)) and item not in seen:
            seen.add(item)
            result.append(item)
            if len(result) >= count:
                break
    return result


def supplement_spots(destination: str, names: list[str], count: int) -> list[str]:
    """保留已有去重景点名称，并用同城本地攻略景点补足至目标数量。"""
    return _supplement_category(
        destination=destination,
        names=names,
        count=count,
        category_key="spots",
        excluded=_EXCLUDED_SUFFIXES,
    )


def supplement_meals(destination: str, names: list[str], count: int) -> list[str]:
    """保留已有去重餐饮名称，并用同城本地攻略餐饮补足至目标数量。"""
    return _supplement_category(
        destination=destination,
        names=names,
        count=count,
        category_key="meals",
    )
