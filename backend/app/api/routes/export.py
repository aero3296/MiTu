from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, Response

from app.models.schemas import Itinerary, TripDetailResponse
from app.services.export_service import itinerary_to_markdown, itinerary_to_pdf_bytes
from app.services.storage_service import get_itinerary_by_trip_id


router = APIRouter(prefix="/export", tags=["export"])


def _build_inline_filename_header(filename: str) -> dict[str, str]:
    """生成兼容中文文件名的响应头。"""
    return {
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(filename)}",
    }


@router.get("/{trip_id}/markdown", response_class=PlainTextResponse)
def export_trip_markdown(trip_id: str) -> PlainTextResponse:
    """把已保存 itinerary 导出为 Markdown 文本。"""
    trip_detail = get_itinerary_by_trip_id(trip_id)
    if trip_detail is None:
        raise HTTPException(status_code=404, detail="Trip not found.")

    markdown = itinerary_to_markdown(trip_detail)
    return PlainTextResponse(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers=_build_inline_filename_header(f"{trip_id}.md"),
    )


@router.get("/{trip_id}/pdf", response_class=Response)
def export_trip_pdf(trip_id: str) -> Response:
    """把已保存 itinerary 导出为 PDF。"""
    trip_detail = get_itinerary_by_trip_id(trip_id)
    if trip_detail is None:
        raise HTTPException(status_code=404, detail="Trip not found.")

    return _pdf_response(trip_detail)


@router.post("/preview/markdown")
def preview_markdown(itinerary: Itinerary) -> PlainTextResponse:
    draft = TripDetailResponse(trip_id=itinerary.trip_id, itinerary=itinerary)
    return PlainTextResponse(itinerary_to_markdown(draft), media_type="text/markdown; charset=utf-8")


@router.post("/preview/pdf")
def preview_pdf(itinerary: Itinerary) -> Response:
    return _pdf_response(TripDetailResponse(trip_id=itinerary.trip_id, itinerary=itinerary))


def _pdf_response(trip_detail: TripDetailResponse) -> Response:
    trip_id = trip_detail.trip_id
    try:
        pdf_bytes = itinerary_to_pdf_bytes(trip_detail)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers=_build_inline_filename_header(f"{trip_id}.pdf"),
    )
