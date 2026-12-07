"""Proceso aislado de pyttsx3; recibe JSON por stdin y usa una voz inglesa."""
import json
import re
import sys


def english_voice(voices):
    candidates = []
    for voice in voices:
        languages = ' '.join(value.decode('utf-8', 'ignore') if isinstance(value, bytes) else str(value)
                             for value in (getattr(voice, 'languages', None) or []))
        descriptor = f"{languages} {getattr(voice, 'id', '')} {getattr(voice, 'name', '')}".lower()
        if re.search(r'\ben(?:[-_][a-z]{2})?\b|english|en-us|en-gb|en_us|en_gb', descriptor):
            candidates.append((2 if any(token in descriptor for token in ('en-us', 'en_us', 'en-gb', 'en_gb')) else 1, voice.id))
    return max(candidates, default=(0, None))[1]


def main():
    payload = json.load(sys.stdin)
    import pyttsx3
    engine = pyttsx3.init()
    try:
        voice = english_voice(engine.getProperty('voices'))
        if voice is None:
            raise RuntimeError('No hay una voz inglesa instalada.')
        engine.setProperty('voice', voice)
        engine.setProperty('rate', int(payload.get('rate', 155)))
        engine.say(str(payload['text'])[:160])
        engine.runAndWait()
    finally:
        engine.stop()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
