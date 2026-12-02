"""Распознавание коротких голосовых сообщений на сервере RISK."""
from functools import lru_cache
from io import BytesIO

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

router = APIRouter()
MAX_AUDIO_BYTES = 2 * 1024 * 1024


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    return WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2, local_files_only=True)


def transcribe(audio: bytes) -> str:
    import av
    import numpy as np

    try:
        with av.open(BytesIO(audio)) as recording:
            if not recording.streams.audio:
                raise HTTPException(422, "Не удалось прочитать запись.")
            resampler = av.AudioResampler(format="flt", layout="mono", rate=16_000)
            chunks = []
            samples = 0
            for frame in recording.decode(audio=0):
                for converted in resampler.resample(frame):
                    samples += converted.samples
                    if samples > 32 * 16_000:
                        raise HTTPException(422, "Запиши голосовое сообщение длиной до 30 секунд.")
                    chunks.append(converted.to_ndarray().ravel())
    except av.error.FFmpegError as exc:
        raise HTTPException(422, "Не удалось прочитать запись.") from exc

    if not chunks:
        return ""
    segments, _ = _model().transcribe(np.concatenate(chunks), language="ru", beam_size=1, vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()


@router.post("/api/dictation")
async def dictation(request: Request) -> dict[str, str]:
    audio = bytearray()
    async for chunk in request.stream():
        if len(audio) + len(chunk) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "Запись слишком большая.")
        audio.extend(chunk)
    if not audio:
        raise HTTPException(422, "Запись пустая.")
    try:
        text = await run_in_threadpool(transcribe, bytes(audio))
    except (ImportError, OSError, RuntimeError) as exc:
        raise HTTPException(503, "Распознавание речи временно недоступно.") from exc
    return {"text": text}
