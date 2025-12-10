import streamlit as st
import google.generativeai as genai
import requests
import os
from dotenv import load_dotenv


load_dotenv("keys.env")
API_KEY = os.getenv("GEMINI_API_KEY")

if not API_KEY:
    st.error("🚨 Gemini API key not found! Please add GEMINI_API_KEY to your keys.env file.")
else:
    genai.configure(api_key=API_KEY)


MODEL_NAME = "gemini-2.0-flash"
API_URL = "http://127.0.0.1:8000"  # FastAPI backend URL

st.set_page_config(page_title="Supplier Onboarding Chatbot", page_icon="🤖", layout="wide")


if "supplier_id" not in st.session_state:
    st.session_state.supplier_id = None
if "messages" not in st.session_state:
    st.session_state.messages = []
if "summary" not in st.session_state:
    st.session_state.summary = None


with st.sidebar:
    st.header("🚀 Start Onboarding")
    name = st.text_input("Enter supplier name:")

    if st.button("Start Onboarding"):
        if not name.strip():
            st.warning("Please enter a valid supplier name.")
        else:
            try:
                
                res = requests.post(f"{API_URL}/start/", data={"name": name})

                if res.status_code == 200:
                    data = res.json()
                    st.session_state.supplier_id = data["supplier_id"]
                    st.session_state.messages = [
                        {"role": "assistant", "message": data["agent_message"]}
                    ]
                    st.success(
                        f"✅ Onboarding started for '{name}' (Supplier ID: {data['supplier_id']})"
                    )
                else:
                    st.error(f"❌ Failed to start onboarding: {res.text}")
            except Exception as e:
                st.error(f"⚠️ Backend connection error: {e}")


st.markdown("## 📎 Upload PAN & GST Documents")
st.markdown("Please upload **both PAN and GST proofs** (PDF or Image).")

col1, col2 = st.columns(2)
with col1:
    pan_file = st.file_uploader(
        "Upload PAN Proof", type=["pdf", "png", "jpg", "jpeg"], key="pan"
    )
with col2:
    gst_file = st.file_uploader(
        "Upload GST Proof", type=["pdf", "png", "jpg", "jpeg"], key="gst"
    )

if pan_file and gst_file:
    if st.button("📤 Upload & Verify Documents"):
        supplier_id = st.session_state.supplier_id
        if not supplier_id:
            st.error("⚠️ Please start onboarding first from the sidebar.")
        else:
            progress = st.progress(0)
            status_text = st.empty()

            try:
               
                status_text.text("🔹 Uploading PAN document...")
                progress.progress(25)

                pan_res = requests.post(
                    f"{API_URL}/upload_doc/",
                    data={"supplier_id": supplier_id, "doc_type": "PAN"},
                    files={"document": (pan_file.name, pan_file, pan_file.type)},
                )

                if pan_res.status_code == 200:
                    st.success("✅ PAN document verified successfully.")
                else:
                    st.error(f"❌ PAN upload failed: {pan_res.text}")

                progress.progress(50)

                # ---------------- Upload GST ----------------
                status_text.text("🔹 Uploading GST document...")
                gst_res = requests.post(
                    f"{API_URL}/upload_doc/",
                    data={"supplier_id": supplier_id, "doc_type": "GST"},
                    files={"document": (gst_file.name, gst_file, gst_file.type)},
                )

                progress.progress(90)

                if gst_res.status_code == 200:
                    data = gst_res.json()
                    st.session_state.summary = data.get("summary", "No summary available.")
                    st.success("✅ GST document verified successfully.")
                    progress.progress(100)
                    status_text.text("🎉 Verification complete.")
                else:
                    st.error(f"❌ GST upload failed: {gst_res.text}")
                    progress.progress(100)

            except Exception as e:
                st.error(f"⚠️ Upload error: {e}")
                progress.progress(100)
else:
    st.info("Please upload **both PAN and GST documents** to continue.")



if st.session_state.summary:
    st.markdown("### 🧾 Onboarding Summary")
    st.write(st.session_state.summary)

st.divider()


st.markdown("## 💬 Chat with Gemini AI Assistant")
st.markdown("You can ask anything — about your onboarding or general questions!")

for msg in st.session_state.messages:
    if msg["role"] == "assistant":
        st.chat_message("assistant").write(msg["message"])
    else:
        st.chat_message("user").write(msg["message"])

# Chat input
user_msg = st.chat_input("Type your message...")

if user_msg:
    st.session_state.messages.append({"role": "user", "message": user_msg})

    # --- CASE 1: User has not started onboarding yet ---
    if not st.session_state.supplier_id:
        ai_reply = (
            "👋 Hi there! Please start onboarding first using the sidebar before I can verify documents "
            "or assist you with supplier details. Once onboarding begins, I’ll guide you through every step."
        )

    # --- CASE 2: User is onboarded ---
    else:
        if not API_KEY:
            ai_reply = "⚠️ Gemini API key not found. Please configure it in your keys.env file."
        else:
            try:
                model = genai.GenerativeModel(MODEL_NAME)
                response = model.generate_content(user_msg)
                ai_reply = response.text.strip()
            except Exception as e:
                ai_reply = f"⚠️ Gemini API error: {str(e)}"

    st.session_state.messages.append({"role": "assistant", "message": ai_reply})
    st.rerun()
