from fastapi import FastAPI, File, Form, UploadFile
from pydantic import BaseModel

app = FastAPI()


class UploadResult(BaseModel):
    """Echo response of the upload endpoint."""

    filename: str
    content_type: str
    content: str
    additional_field: str


@app.post("/upload")
async def create_upload_file(my_document: UploadFile = File(...), additional_field: str = Form()) -> UploadResult:  # noqa: B008
    """Endpoint demonstrating file upload."""

    return UploadResult(
        filename=my_document.filename,
        content_type=my_document.content_type,
        content=(await my_document.read()).decode("utf-8"),
        additional_field=additional_field,
    )
