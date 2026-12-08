"""Adaptadores de interpretación de audio Gemini/Groq.

Los proveedores solo proponen un nombre de comando. El backend resuelve el ID y
el código desde el catálogo vigente; este módulo nunca ejecuta movimientos.
"""
import json
import re


def _json_object(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^\`\`\`(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*\`\`\`$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("El proveedor no devolvió JSON")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("La respuesta del proveedor no es un objeto")
    return value


def _prompt(catalog: list[dict]) -> str:
    safe_catalog = [
        {"nombre": str(c["nombre"]), "descripcion": str(c.get("descripcion") or "")}
        for c in catalog if c.get("activo")
    ]
    return (
        "Eres un intérprete de órdenes de una excavadora IoT. Analiza el audio y "
        "devuelve exclusivamente JSON con las claves transcripcion y comando. "
        "comando debe ser exactamente un nombre de esta lista o null: "
        + json.dumps(safe_catalog, ensure_ascii=False)
        + ". No inventes comandos ni códigos. Si hay negación, duda, silencio, "
        "más de una instrucción, una instrucción condicional o un nombre que no "
        "coincida claramente con un único comando, devuelve comando null. "
        "No ejecutes nada. Ejemplo: "
        '{"transcripcion":"avanza","comando":"AVANZAR"}'
    )


def _gemini(audio: bytes, mime_type: str, catalog: list[dict], api_key: str, model: str) -> dict:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=[
            types.Part.from_bytes(data=audio, mime_type=mime_type),
            _prompt(catalog),
        ],
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    return _json_object(getattr(response, "text", "") or "")


def _groq(audio: bytes, mime_type: str, filename: str, catalog: list[dict],
          api_key: str, stt_model: str, chat_model: str) -> dict:
    from groq import Groq

    client = Groq(api_key=api_key)
    transcription = client.audio.transcriptions.create(
        file=(filename, audio),
        model=stt_model,
        language="es",
        response_format="json",
    )
    transcript = str(getattr(transcription, "text", "") or "").strip()
    completion = client.chat.completions.create(
        model=chat_model,
        messages=[
            {"role": "system", "content": _prompt(catalog) + " Devuelve JSON."},
            {"role": "user", "content": transcript},
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )
    result = _json_object(completion.choices[0].message.content or "")
    result["transcripcion"] = transcript
    return result


def interpret_audio(audio: bytes, mime_type: str, filename: str, provider: str,
                    catalog: list[dict], settings) -> dict:
    if provider == "gemini":
        key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else ""
        if not key:
            raise RuntimeError("GEMINI_API_KEY no está configurada en el servidor")
        return _gemini(audio, mime_type, catalog, key, settings.voice_gemini_model)
    if provider == "groq":
        key = settings.groq_api_key.get_secret_value() if settings.groq_api_key else ""
        if not key:
            raise RuntimeError("GROQ_API_KEY no está configurada en el servidor")
        return _groq(
            audio, mime_type, filename, catalog, key,
            settings.voice_groq_stt_model, settings.voice_groq_chat_model,
        )
    raise ValueError("Proveedor no válido; selecciona Gemini o Groq")
