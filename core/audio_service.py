"""Cada solicitud TTS corre en su hilo daemon; Tk nunca espera al motor de voz."""
import json
from itertools import count
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from core.paths import is_packaged

ROOT = Path(__file__).resolve().parents[1]


def pronunciation_text(term):
    text = str(term).strip().replace('…', '')
    text = re.sub(r'\([^)]*\)', '', text)
    text = text.split('/')[0].strip()
    text = re.sub(r'\s+', ' ', text)
    aliases = {'colombus': 'Columbus', '5ft 2in': 'five feet two inches',
               'as...as': 'as tall as', 'either...or': 'either this or that'}
    return aliases.get(text.lower(), text)[:160]


def native_command(platform=None):
    platform = platform or sys.platform
    if platform == 'win32':
        # El texto va por stdin; nunca se interpola dentro de código PowerShell.
        script = ("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
                  "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v=$s.GetInstalledVoices() | Where-Object {$_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'en'} | Select-Object -First 1; "
                  "if ($null -eq $v) {throw 'Install an English speech voice'}; "
                  "$s.SelectVoice($v.VoiceInfo.Name); $s.Rate=-1; "
                  "$s.Speak([Console]::In.ReadToEnd()); $s.Dispose();")
        executable = 'powershell.exe'
        if is_packaged():
            executable = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) /
                             'System32' / 'WindowsPowerShell' / 'v1.0' / executable)
        return [executable, '-NoProfile', '-NonInteractive', '-Command', script]
    if platform == 'darwin' and shutil.which('say'):
        return ['say', '-v', 'Samantha', '-r', '155']
    for executable in ('espeak-ng', 'espeak'):
        if shutil.which(executable):
            return [executable, '-v', 'en-us', '-s', '155', '--stdin']
    return None


class SpeechService:
    def __init__(self):
        self.events = queue.Queue()
        self.closed = threading.Event()
        self.process = None
        self.lock = threading.Lock()
        self._playback_lock = threading.Lock()
        self._sequence = count(1)
        self._latest_request = 0

    def speak(self, term, rate=155):
        text = pronunciation_text(term)
        if not text or self.closed.is_set():
            return
        request_id = next(self._sequence)
        self._latest_request = request_id
        # No inicializa pyttsx3, espera procesos ni toca widgets en este método.
        worker = threading.Thread(target=self._work_request, args=(request_id, text, rate),
                                  name=f'EnglishFlow-TTS-{request_id}', daemon=True)
        worker.start()
        return worker

    def _run(self, command, input_text, timeout=18):
        kwargs = {'stdin': subprocess.PIPE, 'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE,
                  'text': True, 'encoding': 'utf-8', 'cwd': str(ROOT)}
        if sys.platform == 'win32':
            kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        with self.lock:
            if self.closed.is_set():
                return False
            process = self.process = subprocess.Popen(command, **kwargs)
        try:
            _, error = process.communicate(input=input_text, timeout=timeout)
            if process.returncode:
                raise RuntimeError(error.strip()[-500:] or 'El motor de voz no pudo reproducir audio.')
            return True
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise RuntimeError('El motor de voz tardó demasiado.') from error
        finally:
            with self.lock:
                if self.process is process:
                    self.process = None

    def _speak(self, text, rate):
        if not is_packaged():
            try:
                return self._run([sys.executable, '-m', 'core.speech_worker'], json.dumps({'text': text, 'rate': rate}))
            except (OSError, RuntimeError):
                pass
        fallback = native_command()
        if fallback is None:
            raise RuntimeError('Instala pyttsx3 y una voz inglesa del sistema. En Linux se necesita eSpeak NG.')
        return self._run(fallback, text)

    def _work_request(self, request_id, text, rate):
        # Serializa voces solo en hilos de audio. De varios clics pendientes,
        # reproduce el último para evitar voces simultáneas y colas largas.
        with self._playback_lock:
            if self.closed.is_set() or request_id != self._latest_request:
                return
            self.events.put(('playing', text))
            try:
                success = self._speak(text, rate)
                if success and not self.closed.is_set():
                    self.events.put(('done', text))
            except (OSError, RuntimeError) as error:
                if not self.closed.is_set():
                    self.events.put(('error', str(error)))

    def close(self):
        self.closed.set()
        # Tampoco espera un bloqueo de Popen o del controlador al cerrar Tk.
        worker = threading.Thread(target=self._stop_process, name='EnglishFlow-TTS-close',
                                  daemon=not is_packaged())
        worker.start()
        return worker

    def _stop_process(self):
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                try:
                    self.process.terminate()
                except OSError:
                    pass  # El proceso puede haber terminado entre poll y terminate.
