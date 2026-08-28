import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile

from app.plate_ai.openrouter import recognize_image, extract_price_from_text

from pydantic import BaseModel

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