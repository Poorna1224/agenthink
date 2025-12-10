from fastapi import FastAPI, UploadFile, File, HTTPException, Form
from fastapi.middleware.cors import CORSMiddleware
import os
import fitz  # PyMuPDF
import pytesseract
from PIL import Image
import cv2
import numpy as np
import logging
import sqlite3
import re
import io


app = FastAPI(title="Supplier Onboarding API", version="1.1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

#
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract text from PDF or scanned PDF using OCR."""
    text = ""
    try:
        pdf = fitz.open(stream=file_bytes, filetype="pdf")
        for page in pdf:
            text += page.get_text("text") or ""
        pdf.close()

        if not text.strip():
            logger.info("Performing OCR for scanned PDF...")
            ocr_text = ""
            for page in fitz.open(stream=file_bytes, filetype="pdf"):
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                text_piece = pytesseract.image_to_string(img)
                ocr_text += text_piece + " "
            text = ocr_text
    except Exception as e:
        logger.error(f"PDF text extraction failed: {e}")
    return text.replace("\n", " ").replace("\x0c", " ").strip()


def extract_image_text_from_bytes(file_bytes: bytes) -> str:
    """Extract text from an image file (bytes)."""
    try:
        nparr = np.frombuffer(file_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Invalid image file")

        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        gray = cv2.bilateralFilter(gray, 11, 75, 75)
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        resized = cv2.resize(thresh, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)

        text = pytesseract.image_to_string(resized, config="--oem 3 --psm 6")
        return text.replace("\n", " ").replace("\x0c", " ").strip()
    except Exception as e:
        logger.error(f"OCR image extraction failed: {e}")
        return ""


def extract_pan_number(text: str):
    """Extract valid PAN number."""
    clean_text = re.sub(r"[^A-Z0-9]", "", text.upper())
    match = re.search(r"[A-Z]{5}[0-9]{4}[A-Z]{1}", clean_text)
    return match.group(0) if match else None


def extract_gst_number(text: str):
    """Extract valid GST number."""
    clean_text = re.sub(r"[^A-Z0-9]", "", text.upper())
    match = re.search(r"\d{2}[A-Z]{5}\d{4}[A-Z]{1}\dZ[A-Z0-9]", clean_text)
    return match.group(0) if match else None


DB_PATH = "suppliers.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            pan_number TEXT,
            gst_number TEXT,
            verified BOOLEAN DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()

init_db()

@app.post("/start/")
def start_onboarding(name: str = Form(...)):
    """Start onboarding for supplier."""
    if not name.strip():
        raise HTTPException(status_code=400, detail="Missing supplier name")

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("INSERT INTO suppliers (name) VALUES (?)", (name,))
    supplier_id = cur.lastrowid
    conn.commit()
    conn.close()

    return {
        "supplier_id": supplier_id,
        "agent_message": f"👋 Welcome {name}! Please upload your PAN and GST documents for verification."
    }


@app.post("/upload_doc/")
async def upload_doc(
    supplier_id: int = Form(...),
    doc_type: str = Form(...),
    document: UploadFile = File(...)
):
    """Upload and verify PAN/GST document."""
    try:
        file_bytes = await document.read()
        ext = document.filename.split(".")[-1].lower()
        text = ""

        if ext in ["jpg", "jpeg", "png"]:
            text = extract_image_text_from_bytes(file_bytes)
        elif ext == "pdf":
            text = extract_text_from_pdf(file_bytes)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported file type: {ext}")

        if not text.strip():
            raise HTTPException(status_code=400, detail="No readable text found in document")

        conn = sqlite3.connect(DB_PATH)
        cur = conn.cursor()
        cur.execute("SELECT name, pan_number, gst_number FROM suppliers WHERE id=?", (supplier_id,))
        supplier = cur.fetchone()
        if not supplier:
            raise HTTPException(status_code=404, detail="Supplier not found")
        name, pan_old, gst_old = supplier

        summary = ""
        if doc_type.upper() == "PAN":
            pan = extract_pan_number(text)
            if not pan:
                raise HTTPException(status_code=400, detail="PAN number not found in document")
            cur.execute("UPDATE suppliers SET pan_number=? WHERE id=?", (pan, supplier_id))
            summary = f"✅ PAN verified successfully: {pan}"

        elif doc_type.upper() == "GST":
            gst = extract_gst_number(text)
            if not gst:
                raise HTTPException(status_code=400, detail="GST number not found in document")
            cur.execute("UPDATE suppliers SET gst_number=?, verified=1 WHERE id=?", (gst, supplier_id))
            summary = f"✅ GST verified successfully: {gst}"

        conn.commit()

        # ✅ Check if both documents are verified → send welcome message
        cur.execute("SELECT pan_number, gst_number FROM suppliers WHERE id=?", (supplier_id,))
        pan_final, gst_final = cur.fetchone()
        conn.close()

        if pan_final and gst_final:
            summary += f"\n🎉 Welcome onboard {name}! Your documents have been successfully verified."

        return {"summary": summary}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in upload_doc: {e}")
        raise HTTPException(status_code=500, detail=f"Internal Server Error: {str(e)}")


@app.get("/")
def root():
    return {"message": "Supplier Onboarding API is running!"}

@app.get("/health")
def health():
    return {"status": "ok", "message": "Backend is healthy"}


@app.get("/suppliers")
def get_all_suppliers():
    """Fetch all suppliers in the database."""
    conn = sqlite3.connect("suppliers.db")
    cur = conn.cursor()
    cur.execute("SELECT id, name, pan_number, gst_number, verified FROM suppliers")
    rows = cur.fetchall()
    conn.close()

    suppliers = [
        {
            "id": row[0],
            "name": row[1],
            "pan_number": row[2],
            "gst_number": row[3],
            "verified": bool(row[4]),
        }
        for row in rows
    ]

    return {"total_suppliers": len(suppliers), "suppliers": suppliers}
