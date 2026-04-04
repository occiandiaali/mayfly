import os, uuid, asyncio, base64
from fastapi import FastAPI, Request, UploadFile, Form
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from supabase import create_client, Client
from dotenv import load_dotenv

import time

# Load environment variables from .env
load_dotenv()


url: str = os.getenv("SUPABASE_URL")
key: str = os.getenv("SUPABASE_KEY")

DOMAIN = os.getenv("DOMAIN")

supabase: Client = create_client(url, key)

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

timers = {}
expiries = {}
preview_types = {}  # new dict to persist MIME type
EXPIRY_SECONDS = 30  # countdown duration

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.post("/generate", response_class=HTMLResponse)
async def generate_link(
    request: Request,
    file: UploadFile = None,
    text: str = Form(None),
    expiry: int = Form(default=30),
):
    file_id = str(uuid.uuid4())
    preview_type = "text/plain"
    content = None

    if file:
        content = await file.read()
        supabase.storage.from_("fastapifileshare").upload(
            file_id,
            content,
            {"content-type": file.content_type}
        )
        preview_type = file.content_type
    elif text:
        content = text.encode()
        supabase.storage.from_("fastapifileshare").upload(
            file_id,
            content,
            {"content-type": "text/plain"}
        )
        preview_type = "text/plain"
    else:
        return HTMLResponse("No file or text provided", status_code=400)

    expiries[file_id] = expiry #time.time() + expiry #expiry to store duration only
    preview_types[file_id] = preview_type  # persist MIME type
    if DOMAIN:
        link = f"{DOMAIN}/view/{file_id}"
    else:
        link = request.url_for("view_file", file_id=file_id)

    file_url = supabase.storage.from_("fastapifileshare").get_public_url(file_id)

    return templates.TemplateResponse(
        "link.html",
        {
            "request": request,
            "link": link,
            "file_url": file_url,
            "preview_type": preview_type,
            "expiry": expiry,
            "file_id": file_id,
        },
    )



@app.delete("/cancel/{file_id}", response_class=HTMLResponse)
async def cancel_file(file_id: str, request: Request):
    supabase.storage.from_("fastapifileshare").remove(file_id)
    # Return empty content to clear preview
    return HTMLResponse("")


@app.get("/view/{file_id}", response_class=HTMLResponse)
async def view_file(request: Request, file_id: str):
    expiry_timestamp = expiries.get(file_id)
    if not expiry_timestamp:
        return HTMLResponse("<h2>Expired</h2>", status_code=404)

    remaining = expiry_timestamp #int(expiry_timestamp - time.time())
    if remaining <= 0:
        return HTMLResponse("<h2>Expired</h2>", status_code=404)
    
    try:
        supabase.storage.from_("fastapifileshare").download(file_id)
        file_url = supabase.storage.from_("fastapifileshare").get_public_url(file_id)
    except Exception:
        
        return HTMLResponse("<h2>Expired</h2>", status_code=404)
    # schedule deletion only when link is opened
    if file_id not in timers:
        asyncio.create_task(delete_after(file_id, remaining))
        timers[file_id] = True

    # store preview_type in a dict like expiries[file_id] if needed
    preview_type = preview_types.get(file_id, "application/octet-stream")

    return templates.TemplateResponse(
        "view.html",
        {
            "request": request,
            "file_id": file_id,
            "file_url": file_url,
            "preview_type": preview_type,
            "expiry": remaining, # instead of expiry, pass remaining time, not original
            "premium_user": False, #toggle later when subs are added
        },
    )



async def delete_after(file_id: str, delay: int):
    await asyncio.sleep(delay)
    try:
        supabase.storage.from_("fastapifileshare").remove([file_id])
    except Exception as e:
        print(f"Error deleting {file_id}: {e}")
    finally:
        # Clean up tracking dicts
        expiries.pop(file_id, None)
        preview_types.pop(file_id, None)
        timers.pop(file_id, None)    