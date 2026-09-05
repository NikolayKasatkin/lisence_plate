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

from app.plate_ai.parser import (
    find_candidate_numbers,
    find_candidate_positions,
)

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
    #    Текст режется на сегменты "от этого номера до
    #    следующего", и для каждого сегмента отдельно пробуем
    #    достать цену регуляркой (extract_price_regex) — она
    #    детерминирована и не путает соседние номера/цены
    #    местами, в отличие от LLM на длинном тексте с
    #    несколькими номерами.
    #
    #    LLM (extract_plates_from_text) дёргаем только для
    #    номеров, которым регулярка не смогла сопоставить цену
    #    в своём сегменте (например общая цена на пару номеров:
    #    "А111АА11 и В222ВВ22 парой 3 млн") — и используем её
    #    результат только для ЭТИХ номеров, не перезаписывая
    #    то, что уже нашла регулярка.
    # =========================================================

    candidates = find_candidate_numbers(text)

    if candidates:

        clean_text, positions = find_candidate_positions(text)

        segment_prices: dict[str, int] = {}

        for i, (start, end, number) in enumerate(positions):

            next_start = (
                positions[i + 1][0]
                if i + 1 < len(positions)
                else len(clean_text)
            )

            segment = clean_text[end:next_start]

            # Первому номеру вдобавок отдаём весь текст ДО него —
            # цену часто пишут перед номером ("600 т.р С228ОО99"), а
            # не только после. Остальным номерам это не нужно: текст
            # между двумя номерами уже целиком достаётся ПРЕДЫДУЩЕМУ
            # (сегмент next_start выше) — если добавить его ещё и
            # СЛЕДУЮЩЕМУ, для списков вида "АА11АА11 - 300т.р,
            # ВВ22ВВ22 - 500т.р" оба номера начнут находить "300".
            if i == 0:
                segment = clean_text[:start] + " " + segment

            price = extract_price_regex(segment)

            if price is not None and number not in segment_prices:
                segment_prices[number] = price

        covered = set(segment_prices.keys())

        unresolved = [
            number
            for number in candidates
            if number not in covered
        ]

        text_numbers = [
            {"number": number, "price": price}
            for number, price in segment_prices.items()
        ]

        if unresolved:

            try:
                text_result = await extract_plates_from_text(text)
                llm_numbers = text_result.get("numbers", [])
            except Exception:
                logger.exception("Text plate extraction failed")
                llm_numbers = []

            for item in llm_numbers:

                number = item.get("number")

                if number and number not in covered:
                    covered.add(number)
                    text_numbers.append(item)

        for item in text_numbers:

            number = item.get("number")

            if number:
                results.setdefault(number, item.get("price"))

        # Номер, который нашёл regex, но цену определить
        # не удалось нигде, всё равно попадает в ответ.
        for number in candidates:

            if number not in results and number not in covered:
                results[number] = None

    # =========================================================
    # 3. Фолбэк: цена написана в тексте отдельно от номера,
    #    а в самом тексте нет НИ ОДНОГО номера-паттерна —
    #    например подпись к фото "300" (номер только на фото).
    #
    #    Работает ТОЛЬКО когда candidates пуст: если в тексте
    #    вообще есть номера (даже не относящиеся к недостающей
    #    цене с фото), слепой прогон regex/LLM по всему тексту
    #    рискует подхватить чужую цену (например относящуюся
    #    к другому номеру/паре в этом же посте) и присвоить её
    #    не тому номеру — это уже разобрал шаг 2 сам.
    #
    #    Сначала регулярка, LLM — только если она не справилась.
    # =========================================================

    missing = [
        number
        for number, price in results.items()
        if price is None
    ]

    if missing and text and not candidates:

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