"""Servidor ABR de DASHLab (versión corregida).

Construye el estado EXACTAMENTE con el orden y la normalización de Pensieve-PPO,
que es con lo que se entrenaron pensieve_ppo.pth y comyco.pth:

  fila 0  fc1_actor   (1) -> bitrate del último segmento / bitrate máximo
  fila 1  fc2_actor   (1) -> búfer (s) / 10
  fila 2  conv1_actor (8) -> historial de throughput en MB/s  (bytes / ms / 1000)
  fila 3  conv2_actor (8) -> historial de tiempo de descarga (s) / 10
  fila 4  conv3_actor (6) -> tamaño del próximo segmento en MB para cada una de las 6 calidades
  fila 5  fc3_actor   (1) -> min(segmentos restantes, 48) / 48
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List
import torch
import torch.nn as nn
import torch.nn.functional as F
import os

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

A_DIM = 6
S_LEN = 8
BUFFER_NORM_FACTOR = 10.0
CHUNK_TIL_VIDEO_END_CAP = 48.0


class PensieveActor(nn.Module):
    def __init__(self):
        super().__init__()
        self.fc1_actor = nn.Linear(1, 128)
        self.fc2_actor = nn.Linear(1, 128)
        self.conv1_actor = nn.Linear(S_LEN, 128)
        self.conv2_actor = nn.Linear(S_LEN, 128)
        self.conv3_actor = nn.Linear(A_DIM, 128)
        self.fc3_actor = nn.Linear(1, 128)
        self.fc4_actor = nn.Linear(768, 128)
        self.pi_head = nn.Linear(128, A_DIM)

    def forward(self, s0, s1, s2, s3, s4, s5):
        x = torch.cat([
            F.relu(self.fc1_actor(s0)), F.relu(self.fc2_actor(s1)),
            F.relu(self.conv1_actor(s2)), F.relu(self.conv2_actor(s3)),
            F.relu(self.conv3_actor(s4)), F.relu(self.fc3_actor(s5)),
        ], dim=-1)
        return self.pi_head(F.relu(self.fc4_actor(x)))


def cargar(path, nombre):
    if not os.path.exists(path):
        print(f"[ERROR] Falta {path}")
        return None
    try:
        obj = torch.load(path, map_location="cpu")
        if isinstance(obj, (list, tuple)):          # pensieve_ppo.pth = [actor, critic]
            obj = obj[0]
        if isinstance(obj, dict) and "model_state_dict" in obj:  # comyco.pth
            obj = obj["model_state_dict"]
        m = PensieveActor()
        m.load_state_dict(obj)                       # strict: falla si algo no encaja
        m.eval()
        print(f"[OK] {nombre} cargado desde '{path}'")
        return m
    except Exception as e:
        print(f"[ERROR] {nombre}: {e}")
        return None


pensieve_model = cargar("models/pensieve_ppo.pth", "Pensieve-PPO")
comyco_model = cargar("models/comyco.pth", "Comyco")


class StateInput(BaseModel):
    buffer_s: float = 0.0
    last_quality: int = 0                 # índice dash.js del último segmento descargado
    bitrates_bps: List[float] = []        # escalera del MPD, de menor a mayor (índices dash.js)
    throughput_hist_bps: List[float] = []
    download_hist_s: List[float] = []
    segment_duration_s: float = 4.0
    remaining_chunks: int = 48


def slot_a_indice(n_video):
    """Asocia cada una de las 6 acciones del modelo a un índice de calidad del video."""
    if n_video <= 1:
        return [0] * A_DIM
    return [round(i * (n_video - 1) / (A_DIM - 1)) for i in range(A_DIM)]


def pad_izq(lst, n):
    lst = list(lst)[-n:]
    return [0.0] * (n - len(lst)) + lst      # Pensieve empieza el historial en ceros


def construir_estado(d: StateInput):
    ladder = d.bitrates_bps or [1.0]
    mapa = slot_a_indice(len(ladder))
    lq = min(max(d.last_quality, 0), len(ladder) - 1)

    s0 = ladder[lq] / max(ladder)
    s1 = d.buffer_s / BUFFER_NORM_FACTOR
    s2 = pad_izq([bps / 8.0 / 1e6 for bps in d.throughput_hist_bps], S_LEN)   # MB/s
    s3 = pad_izq([t / BUFFER_NORM_FACTOR for t in d.download_hist_s], S_LEN)
    s4 = [ladder[mapa[i]] * d.segment_duration_s / 8.0 / 1e6 for i in range(A_DIM)]  # MB (estimado CBR)
    s5 = min(max(d.remaining_chunks, 0), CHUNK_TIL_VIDEO_END_CAP) / CHUNK_TIL_VIDEO_END_CAP

    t = lambda v: torch.tensor([v], dtype=torch.float32)
    return (t([s0]), t([s1]), t(s2), t(s3), t(s4), t([s5])), mapa


def inferir(modelo, nombre, d: StateInput):
    if modelo is None:
        return {"quality": 0, "error": f"{nombre} no cargado"}
    estado, mapa = construir_estado(d)
    with torch.no_grad():
        probs = F.softmax(modelo(*estado), dim=-1).squeeze()
    accion = int(torch.argmax(probs).item())
    return {"quality": mapa[accion], "action": accion, "probabilities": probs.tolist()}


@app.get("/")
def home():
    return {"status": "ABR server", "pensieve_loaded": pensieve_model is not None,
            "comyco_loaded": comyco_model is not None, "num_actions": A_DIM}


@app.post("/predict-pensieve")
def predict_pensieve(d: StateInput):
    return inferir(pensieve_model, "Pensieve", d)


@app.post("/predict-comyco")
def predict_comyco(d: StateInput):
    return inferir(comyco_model, "Comyco", d)
