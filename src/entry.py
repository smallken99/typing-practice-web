from datetime import datetime, timedelta, timezone
import hmac
import json
from urllib.parse import unquote, urlsplit
import uuid

from workers import Response, WorkerEntrypoint, wsgi

from app_flask import app, split_question_lines

QUESTIONS_META_KEY = "questions.json"
MAX_UPLOAD_BYTES = 1 * 1024 * 1024  # 1 MB
TAIPEI_TZ = timezone(timedelta(hours=8))


def _check_admin_passcode(request, env) -> Response | None:
    """驗證上傳與刪除題庫請求的管理密碼。"""
    expected = getattr(env, "ADMIN_PASSCODE", None)
    if not expected:
        return Response.from_json(
            {"error": "伺服器尚未設定管理密碼 (ADMIN_PASSCODE)"},
            status=503,
        )
    provided = request.headers.get("X-Admin-Passcode") or ""
    if not hmac.compare_digest(
        provided.encode("utf-8"), str(expected).encode("utf-8")
    ):
        return Response.from_json(
            {"error": "管理密碼錯誤或未提供"},
            status=401,
        )
    return None


async def _load_metadata(bucket) -> dict:
    """從 R2 讀取 questions.json 元資料。"""
    obj = await bucket.get(QUESTIONS_META_KEY)
    if obj is None:
        return {}
    raw_text = await obj.text()
    if not raw_text.strip():
        return {}
    return json.loads(raw_text)


async def _save_metadata(bucket, metadata: dict) -> None:
    """將 questions.json 元資料寫回 R2。"""
    payload = json.dumps(metadata, ensure_ascii=False, indent=2)
    await bucket.put(QUESTIONS_META_KEY, payload)


async def _handle_list_questions(bucket) -> Response:
    """列出所有已上傳題庫清單。"""
    metadata = await _load_metadata(bucket)
    question_list = [
        {
            "id": key,
            "name": value["name"],
            "total_chars": value["total_chars"],
            "uploaded_at": value["uploaded_at"],
        }
        for key, value in metadata.items()
    ]
    return Response.from_json({"questions": question_list})


async def _handle_load_questions(bucket, question_id: str) -> Response:
    """依題庫 ID 從 R2 載入題目內容。"""
    metadata = await _load_metadata(bucket)
    if question_id not in metadata:
        return Response.from_json({"error": "題目不存在"}, status=404)

    r2_key = metadata[question_id].get("filepath", f"uploads/{question_id}.txt")
    obj = await bucket.get(r2_key)
    if obj is None:
        return Response.from_json({"error": "題目檔案不存在"}, status=404)

    content = await obj.text()
    questions, total_chars = split_question_lines(content)
    return Response.from_json(
        {"questions": questions, "total_chars": total_chars, "id": question_id}
    )


async def _handle_upload_file(request, env, bucket) -> Response:
    """驗證管理密碼後上傳 .txt 題庫至 R2 並更新元資料。"""
    auth_error = _check_admin_passcode(request, env)
    if auth_error is not None:
        return auth_error

    try:
        form = await request.form_data()
    except Exception:
        return Response.from_json({"error": "無效的表單資料"}, status=400)

    if "file" not in form:
        return Response.from_json({"error": "未選擇檔案"}, status=400)

    uploaded = form["file"]
    filename = getattr(uploaded, "name", "")
    if not filename:
        return Response.from_json({"error": "未選擇檔案"}, status=400)

    if not filename.lower().endswith(".txt"):
        return Response.from_json({"error": "僅支援 .txt 檔案"}, status=400)

    if uploaded.size > MAX_UPLOAD_BYTES:
        return Response.from_json({"error": "檔案大小不可超過 1 MB"}, status=400)

    try:
        raw_bytes = await uploaded.bytes()
        content = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return Response.from_json({"error": "檔案必須為 UTF-8 編碼"}, status=400)

    questions, total_chars = split_question_lines(content)
    if not questions:
        return Response.from_json({"error": "題庫內容不可為空"}, status=400)

    unique_id = str(uuid.uuid4())
    r2_key = f"uploads/{unique_id}.txt"
    await bucket.put(r2_key, content)

    custom_name = str(form["name"]).strip() if "name" in form else ""
    display_name = custom_name or filename

    metadata = await _load_metadata(bucket)
    metadata[unique_id] = {
        "name": display_name,
        "filepath": r2_key,
        "total_chars": total_chars,
        "uploaded_at": datetime.now(TAIPEI_TZ).isoformat(),
    }
    await _save_metadata(bucket, metadata)

    return Response.from_json(
        {"questions": questions, "total_chars": total_chars, "id": unique_id}
    )


async def _handle_delete_questions(request, env, bucket, question_id: str) -> Response:
    """驗證管理密碼後自 R2 刪除指定題庫。"""
    auth_error = _check_admin_passcode(request, env)
    if auth_error is not None:
        return auth_error

    metadata = await _load_metadata(bucket)
    if question_id not in metadata:
        return Response.from_json({"error": "題目不存在"}, status=404)

    r2_key = metadata[question_id].get("filepath", f"uploads/{question_id}.txt")
    await bucket.delete(r2_key)
    del metadata[question_id]
    await _save_metadata(bucket, metadata)

    return Response.from_json({"message": "題目已刪除"})


class Default(WorkerEntrypoint):
    """混合式 Worker 進入點：非同步 R2 路由直接處理，其餘轉發至 Flask WSGI。"""

    async def fetch(self, request):
        path = urlsplit(request.url).path
        method = (
            str(request.method.value)
            if hasattr(request.method, "value")
            else str(request.method)
        )
        bucket = self.env.TYPING_BUCKET

        if method == "GET" and path == "/list_questions":
            return await _handle_list_questions(bucket)

        if method == "GET" and path.startswith("/load_questions/"):
            question_id = unquote(path[len("/load_questions/") :]).strip("/")
            if not question_id or "/" in question_id:
                return Response.from_json({"error": "無效的題目 ID"}, status=400)
            return await _handle_load_questions(bucket, question_id)

        if method == "POST" and path == "/upload_file":
            return await _handle_upload_file(request, self.env, bucket)

        if method == "DELETE" and path.startswith("/delete_questions/"):
            question_id = unquote(path[len("/delete_questions/") :]).strip("/")
            if not question_id or "/" in question_id:
                return Response.from_json({"error": "無效的題目 ID"}, status=400)
            return await _handle_delete_questions(request, self.env, bucket, question_id)

        return await wsgi.fetch(app, request, self.env)
