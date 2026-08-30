import logging
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from app.plate_ai.openrouter import (
    recognize_image,
    extract_price_from_text,
    extract_plates_from_text,
)

from app.plate_ai.parser import find_candidate_numbers

from app.valuation.price_extractor import (
    extract_price as extract_price_regex,
)

from pydantic import BaseModel

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Plate AI",
    version="1.0.0",
)


@app.get("/health")
async def health():
    return {
        "status": "ok"
    }


@app.post("/recognize")
async def recognize(
    file: UploadFile = File(...)
):
    if not file.content_type:
        raise HTTPException(
            status_code=400,
            detail="File content type is missing",
        )

    if not file.content_type.startswith(
        "image/"
    ):
        raise HTTPException(
            status_code=400,
            detail="Only image files are supported",
        )

    suffix = (
        Path(file.filename).suffix
        if file.filename
        else ".jpg"
    )

    temp_path = None

    try:
        content = await file.read()

        if not content:
            raise HTTPException(
                status_code=400,
                detail="Empty image",
            )

        with tempfile.NamedTemporaryFile(
            suffix=suffix,
            delete=False,
        ) as tmp:

            tmp.write(content)
            temp_path = tmp.name

        result = await recognize_image(
            temp_path
        )

        numbers = result["numbers"]

        return {
            "recognized": len(numbers) > 0,
            "count": len(numbers),
            "numbers": numbers,
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=str(exc),
        )

    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


class PriceRequest(BaseModel):
    text: str

@app.post("/extract-price")
async def extract_price(
    request: PriceRequest,
):

    price = await extract_price_from_text(
        request.text
    )

    return {
        "price": price
    }


@app.post("/extract-plates")
async def extract_plates(
    request: PriceRequest,
):

    result = await extract_plates_from_text(
        request.text
    )

    return {
        "numbers": result.get("numbers", [])
    }


@app.post("/list-plates")
async def list_plates(
    text: str = Form(""),
    photos: list[UploadFile] = File(default=[]),
):
    """
    Единая точка входа: текст поста + его фото -> список
    всех номеров с ценами.

    Другие сервисы должны использовать только этот эндпоинт
    вместо того, чтобы дёргать /recognize и /extract-plates
    по отдельности и склеивать результат самостоятельно.
    """

    results: dict[str, int | None] = {}

    # =========================================================
    # 1. Фото — recognize_image вызывается in-process,
    #    без лишнего HTTP-прыжка.
    # =========================================================

    for photo in photos:

        content = await photo.read()

        if not content:
            continue

        suffix = (
            Path(photo.filename).suffix
            if photo.filename
            else ".jpg"
        )

        temp_path = None

        try:
            with tempfile.NamedTemporaryFile(
                suffix=suffix,
                delete=False,
            ) as tmp:

                tmp.write(content)
                temp_path = tmp.name

            result = await recognize_image(
                temp_path
            )

            for item in result.get("numbers", []):

                number = item.get("number")

                if number:
                    results[number] = item.get("price")

        except Exception:

            logger.exception(
                "Recognition failed for uploaded photo: %s",
                photo.filename,
            )

        finally:

            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

    # =========================================================
    # 2. Текст — сначала дешёвый regex-фильтр на номера.
    #
    #    Один номер в тексте: цену сначала пробуем достать
    #    регуляркой (extract_price_regex) — она детерминирована
    #    и не путает "300" с "300 000 000". LLM дёргаем только
    #    если регулярка не справилась, либо номеров несколько
    #    (тогда нужно ИИ, чтобы сопоставить каждой цену).
    # =========================================================

    candidates = find_candidate_numbers(text)

    if candidates:

        text_numbers = []

        if len(candidates) == 1:
            regex_price = extract_price_regex(text)

            if regex_price is not None:
                text_numbers = [
                    {
                        "number": candidates[0],
                        "price": regex_price,
                    }
                ]

        if not text_numbers:

            try:
                text_result = await extract_plates_from_text(text)
                text_numbers = text_result.get("numbers", [])
            except Exception:
                logger.exception("Text plate extraction failed")
                text_numbers = []

        covered = set()

        for item in text_numbers:

            number = item.get("number")

            if number:
                covered.add(number)
                results.setdefault(number, item.get("price"))

        # Номер, который нашёл regex, но цену определить
        # не удалось, всё равно попадает в ответ.
        for number in candidates:

            if number not in results and number not in covered:
                results[number] = None

    # =========================================================
    # 3. Фолбэк: цена написана в тексте отдельно от номера
    #    (например подпись к фото "300"), поэтому номер
    #    (с фото или из текста) остался без цены.
    #
    #    Сначала регулярка, LLM — только если она не справилась.
    # =========================================================

    missing = [
        number
        for number, price in results.items()
        if price is None
    ]

    if missing and text:

        fallback_price = extract_price_regex(text)

        if fallback_price is None:

            try:
                fallback_price = await extract_price_from_text(text)
            except Exception:
                logger.exception("Fallback price extraction failed")
                fallback_price = None

        if fallback_price is not None:

            for number in missing:
                results[number] = fallback_price

    return {
        "numbers": [
            {"number": number, "price": price}
            for number, price in results.items()
        ]
    }