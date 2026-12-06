"""Detector YOLO de producto como subproceso del entorno de entrenamiento.

torch y ultralytics viven en `backend/.venv-train`, no en el entorno de la app. Por eso la app llama a
`training/infer_yolo.py` con ese Python. El proceso se conserva entre análisis para reutilizar el modelo cargado.

Pesos: el checkpoint registrado en `data/training/status.json` (ver app/training.py).
Python: `SHELFVISION_TRAIN_PYTHON` si está definido; si no, `backend/.venv-train/Scripts/python.exe`.
"""
import atexit
import json, os, subprocess, tempfile
from queue import Empty, Queue
from threading import Lock, Thread
from contextvars import ContextVar
ACTIVE_WEIGHTS = ContextVar("regova_active_weights", default=None)

import cv2
import numpy as np

from app.training import DATA_DIR, TRAIN_STATUS

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TIMEOUT_S = 120


class DetectorUnavailable(RuntimeError):
    pass


class _DetectorWorker:
    def __init__(self):
        self.lock = Lock()
        self.process = None
        self.key = None

    def _stop(self):
        if self.process is None:
            return
        process, self.process = self.process, None
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdin.close()
        process.stdout.close()

    def close(self):
        with self.lock:
            self._stop()

    @staticmethod
    def _read_responses(stdout, responses):
        try:
            for line in stdout:
                responses.put(line)
        finally:
            responses.put(None)

    def detect(self, python, weights, image, conf):
        key = (python, weights, os.environ.get("REGOVA_YOLO_DEVICE", "auto"))
        with self.lock:
            try:
                if self.key != key or self.process is None or self.process.poll() is not None:
                    self._stop()
                    runtime_env = os.environ.copy()
                    config_dir = runtime_env.setdefault(
                        "YOLO_CONFIG_DIR", os.path.join(DATA_DIR, "training", "ultralytics_config"))
                    os.makedirs(config_dir, exist_ok=True)
                    self.process = subprocess.Popen(
                        [python, "-u", "-m", "training.infer_yolo", "--weights", weights, "--serve"],
                        cwd=BACKEND_DIR, env=runtime_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        text=True, encoding="utf-8", errors="replace", bufsize=1,
                    )
                    self.key = key
                    self.responses = Queue()
                    Thread(target=self._read_responses, args=(self.process.stdout, self.responses), daemon=True).start()
                self.process.stdin.write(json.dumps({"image": image, "conf": conf}) + "\n")
                self.process.stdin.flush()
                line = self.responses.get(timeout=TIMEOUT_S)
                if line is None:
                    raise DetectorUnavailable("El proceso del detector se cerró sin responder")
                result = json.loads(line)
            except Empty as error:
                self._stop()
                raise DetectorUnavailable("El detector tardó demasiado") from error
            except (OSError, ValueError) as error:
                self._stop()
                raise DetectorUnavailable("No se pudo comunicar con el detector") from error
            if "error" in result:
                self._stop()
                raise DetectorUnavailable("Falló el detector: " + result["error"][:300])
            return result


_worker = _DetectorWorker()
atexit.register(_worker.close)


def _python() -> str:
    env = os.environ.get("SHELFVISION_TRAIN_PYTHON")
    if env:
        return env
    runtime = os.path.join(DATA_DIR, "training", "runtime.json")
    if os.path.isfile(runtime):
        with open(runtime, encoding="utf-8") as f:
            configured = json.load(f).get("train_python")
        if configured:
            return os.path.normpath(configured if os.path.isabs(configured) else os.path.join(BACKEND_DIR, configured))
    return os.path.join(BACKEND_DIR, ".venv-train", "Scripts", "python.exe")


def _weights() -> str:
    override = ACTIVE_WEIGHTS.get()
    if override:
        if not os.path.isfile(override):
            raise DetectorUnavailable("No se encontró la versión registrada del modelo")
        return override
    try:
        with open(TRAIN_STATUS, encoding="utf-8") as f:
            ckpt = json.load(f)["checkpoint"]
    except (OSError, KeyError, json.JSONDecodeError) as e:
        raise DetectorUnavailable("No hay un checkpoint registrado en data/training/status.json") from e
    path = os.path.join(BACKEND_DIR, ckpt)
    if not os.path.isfile(path):
        raise DetectorUnavailable(f"El checkpoint registrado no existe: {ckpt}")
    return path


PRODUCT_CLASS = 0  # 0 = producto
EMPTY_CLASS = 1  # 1 = vacío


def detect_all(img_bgr: np.ndarray, conf: float = 0.25) -> dict:
    """Productos y espacios vacíos en una sola inferencia.

    Devuelve {"productos": (cajas, confianzas), "vacios": (cajas, confianzas)}; cajas en píxeles de `img_bgr`.
    Lanza DetectorUnavailable si falta el Python de entrenamiento, el checkpoint o el subproceso falla.
    """
    python, weights = _python(), _weights()
    if not os.path.isfile(python):
        raise DetectorUnavailable(f"No se encontró el Python de entrenamiento: {python}")
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "imagen.jpg")
        cv2.imwrite(src, img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        out = _worker.detect(python, weights, src, conf)
    rows = np.asarray(out["boxes"], dtype=np.float64).reshape(-1, 6)
    h0, w0 = out["height"], out["width"]
    h1, w1 = img_bgr.shape[:2]
    # El detector trabaja sobre la foto original; la imagen analizada puede estar reducida.
    sx, sy = w1 / w0, h1 / h0

    def pick(cls):
        r = rows[rows[:, 5] == cls]
        return r[:, :4] * [sx, sy, sx, sy], r[:, 4]

    return {"productos": pick(PRODUCT_CLASS), "vacios": pick(EMPTY_CLASS)}


def detect_products(img_bgr: np.ndarray, conf: float = 0.25) -> tuple[np.ndarray, np.ndarray]:
    """Solo las cajas de producto (compatibilidad). Ver detect_all."""
    return detect_all(img_bgr, conf)["productos"]


def warm_up(weights):
    token = ACTIVE_WEIGHTS.set(str(weights))
    try:
        detect_all(np.zeros((1024, 1024, 3), dtype=np.uint8))
    finally:
        ACTIVE_WEIGHTS.reset(token)


def close_detector():
    _worker.close()
