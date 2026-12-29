import os
import tempfile
import shutil
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.background import BackgroundTask
import pyflp

app = FastAPI(title="FLP Cleaner & Auditor")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CATEGORY_RULES = [
    {"keywords": ["kick", "snare", "clap", "hat", "hihat", "perc", "rim", "crash", "drum"], "group": "DRUMS", "color": 0x0000FF},
    {"keywords": ["808", "bass", "sub", "reese"], "group": "BASS", "color": 0x800080},
    {"keywords": ["melody", "piano", "keys", "synth", "guitar", "pad", "arp", "lead", "bell", "flute"], "group": "MELODY", "color": 0xFF8000},
    {"keywords": ["vocal", "vox", "acapella", "voice", "choir", "adlib"], "group": "VOCAL", "color": 0x00FFFF},
    {"keywords": ["fx", "riser", "impact", "sweep", "transition", "noise"], "group": "FX", "color": 0x00FF00},
]

def classify_name(name: str):
    if not name:
        return None
    lower_name = name.lower()
    for rule in CATEGORY_RULES:
        if any(kw in lower_name for kw in rule["keywords"]):
            return rule
    return None

def cleanup_temp(path: str):
    if os.path.exists(path):
        os.remove(path)

@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()

@app.get("/manifest.json")
async def serve_manifest():
    return JSONResponse({
        "name": "FLP Cleaner & Auditor",
        "short_name": "FLP Cleaner",
        "description": "Organizador e auditor automático de projetos do FL Studio",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#09090b",
        "theme_color": "#f97316",
        "icons": [
            {"src": "https://placehold.co", "sizes": "192x192", "type": "image/png"},
            {"src": "https://placehold.co", "sizes": "512x512", "type": "image/png"}
        ]
    })

@app.post("/api/analyze")
async def analyze_flp(file: UploadFile = File(...)):
    if not file.filename.endswith(".flp"):
        raise HTTPException(status_code=400, detail="Por favor, envie um arquivo .flp válido.")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".flp") as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name

    try:
        project = pyflp.parse(tmp_path)
        channels_info = []
        unnamed_channels = 0
        plugins_detected = set()

        for idx, ch in enumerate(project.channels):
            ch_name = getattr(ch, "name", "") or ""
            is_unnamed = not ch_name or ch_name.lower().startswith("sampler") or ch_name.lower().startswith("insert")
            if is_unnamed:
                unnamed_channels += 1
            
            plugin_name = getattr(getattr(ch, "plugin", None), "name", None)
            if plugin_name:
                plugins_detected.add(str(plugin_name))

            channels_info.append({
                "index": idx + 1,
                "name": ch_name if ch_name else f"Sem Nome #{idx + 1}",
                "is_unnamed": is_unnamed,
                "suggested_group": (classify_name(ch_name) or {}).get("group", "OUTROS")
            })

        unnamed_inserts = 0
        for insert in project.mixer:
            ins_name = getattr(insert, "name", "") or ""
            if not ins_name or ins_name.startswith("Insert "):
                unnamed_inserts += 1

        issues = []
        if unnamed_channels > 0:
            issues.append(f"{unnamed_channels} canais no Channel Rack sem nome claro.")
        if unnamed_inserts > 5:
            issues.append(f"{unnamed_inserts} faixas no Mixer ainda estão com o nome padrão ('Insert').")
        if not issues:
            issues.append("Projeto bem estruturado! Apenas pequenos ajustes visuais recomendados.")

        return {
            "filename": file.filename,
            "version": str(getattr(project, "version", "Desconhecida")),
            "tempo": getattr(project, "tempo", 120),
            "total_channels": len(channels_info),
            "plugins": list(plugins_detected),
            "channels": channels_info[:30],
            "issues": issues
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao ler o arquivo .flp: {str(e)}")
    finally:
        cleanup_temp(tmp_path)

@app.post("/api/clean")
async def clean_flp(file: UploadFile = File(...)):
    if not file.filename.endswith(".flp"):
        raise HTTPException(status_code=400, detail="Por favor, envie um arquivo .flp válido.")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".flp") as tmp_in:
        shutil.copyfileobj(file.file, tmp_in)
        in_path = tmp_in.name

    out_path = in_path.replace(".flp", "_ORGANIZADO.flp")

    try:
        project = pyflp.parse(in_path)

        for ch in project.channels:
            ch_name = getattr(ch, "name", "") or ""
            rule = classify_name(ch_name)
            if rule:
                if not ch_name.startswith(f"[{rule['group']}]"):
                    ch.name = f"[{rule['group']}] {ch_name}"
                try:
                    ch.color = rule["color"]
                except Exception:
                    pass

        for insert in project.mixer:
            ins_name = getattr(insert, "name", "") or ""
            rule = classify_name(ins_name)
            if rule:
                if not ins_name.startswith(f"[{rule['group']}]"):
                    insert.name = f"[{rule['group']}] {ins_name}"
                try:
                    insert.color = rule["color"]
                except Exception:
                    pass

        pyflp.save(project, out_path)
        cleanup_temp(in_path)

        clean_filename = file.filename.replace(".flp", "_ORGANIZADO.flp")
        return FileResponse(
            path=out_path,
            filename=clean_filename,
            media_type="application/octet-stream",
            background=BackgroundTask(cleanup_temp, out_path)
        )
    except Exception as e:
        cleanup_temp(in_path)
        cleanup_temp(out_path)
        raise HTTPException(status_code=500, detail=f"Erro ao organizar o arquivo: {str(e)}")
