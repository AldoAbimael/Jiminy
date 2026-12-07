"""Regresiones de clics nativos de CTk y audio concurrente, sin pantalla ni altavoz."""
import queue
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import customtkinter as ctk
from core.audio_service import SpeechService
from gui.animations import AnimatedButton
from gui.app import ModernEnglishApp
from test_flow import Widget


@unittest.skipUnless(hasattr(ctk.CTkButton, '_on_release'),
                     'La regresión de liberación del ratón corresponde a CustomTkinter 6.')
class NativeClickTests(unittest.TestCase):
    def button(self):
        # Se ejecutan los manejadores reales de CTk; solo se sustituye el dibujo.
        button=AnimatedButton.__new__(AnimatedButton)
        button._animation_ready=True
        button._state='normal'; button._hover=False
        button._mouse_inside=False; button._click_animation_running=False
        button._rest_color=button._fg_color='#111111'; button._over_color='#eeeeee'
        button._text_label=button._image_label=None
        button._canvas=Mock(); button._apply_appearance_mode=lambda value:value
        button._animate=Mock()
        button.after=Mock()
        button._command=Mock()
        return button

    def test_mouse_enter_then_release_executes_command_once(self):
        button=self.button()
        button._on_enter()
        self.assertTrue(button._mouse_inside)
        ctk.CTkButton._on_release(button)
        button._command.assert_called_once_with()
        self.assertTrue(button._click_animation_running)

    def test_leaving_or_disabling_button_does_not_execute_command(self):
        button=self.button()
        button._on_enter(); button._on_leave()
        self.assertFalse(button._mouse_inside)
        ctk.CTkButton._on_release(button)
        button._command.assert_not_called()
        button._on_enter(); button._state='disabled'
        ctk.CTkButton._on_release(button)
        button._command.assert_not_called()

    def test_native_click_animation_allows_following_click(self):
        button=self.button()
        button._on_enter(); ctk.CTkButton._on_release(button)
        ctk.CTkButton._click_animation(button)
        self.assertTrue(button._mouse_inside)
        ctk.CTkButton._on_release(button)
        self.assertEqual(button._command.call_count,2)

    def test_command_can_replace_itself_during_navigation(self):
        button=self.button(); destination=Mock()
        button._command=lambda:setattr(button, '_command', destination)
        button._on_enter(); ctk.CTkButton._on_release(button)
        ctk.CTkButton._click_animation(button)
        ctk.CTkButton._on_release(button)
        destination.assert_called_once_with()


class ThreadedAudioTests(unittest.TestCase):
    def test_startup_does_not_initialize_audio_or_create_processes(self):
        with patch('core.audio_service.subprocess.Popen') as launch:
            service=SpeechService()
            launch.assert_not_called()
            self.assertIsNone(service.process)
            self.assertTrue(service.events.empty())
        service.close().join(1)

    def test_each_audio_call_uses_daemon_thread_and_tcl_events_continue(self):
        service=SpeechService(); entered=threading.Event(); release=threading.Event()
        threads=[]
        def engine(text, rate):
            threads.append(threading.current_thread())
            entered.set()
            release.wait(2)
            return True
        with patch.object(service,'_speak',side_effect=engine):
            worker=service.speak('write')
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(worker.daemon)
                self.assertIsNot(worker,threading.current_thread())
                self.assertTrue(worker.is_alive())
                # Tcl procesa un evento mientras el motor de voz sigue detenido.
                interpreter=tk.Tcl(); heartbeat=[]
                interpreter.after(0,lambda:heartbeat.append('evento procesado'))
                interpreter.eval('update')
                self.assertEqual(heartbeat,['evento procesado'])
                self.assertTrue(worker.is_alive())
            finally:
                release.set(); worker.join(2); service.close().join(1)
        self.assertEqual(threads,[worker])

    def test_rapid_requests_use_independent_threads_and_only_latest_pending_voice(self):
        service=SpeechService(); entered=threading.Event(); release=threading.Event()
        played=[]
        def engine(text, rate):
            played.append(text)
            if text=='first':
                entered.set(); release.wait(2)
            return True
        with patch.object(service,'_speak',side_effect=engine):
            first=service.speak('first')
            try:
                self.assertTrue(entered.wait(1))
                second=service.speak('second'); third=service.speak('third')
                self.assertEqual(len({id(first),id(second),id(third)}),3)
                self.assertTrue(all(worker.daemon for worker in (first,second,third)))
            finally:
                release.set()
                for worker in (first,locals().get('second'),locals().get('third')):
                    if worker: worker.join(2)
                service.close().join(1)
        self.assertEqual(played,['first','third'])

    def test_audio_failure_is_reported_without_tk_calls(self):
        service=SpeechService()
        with patch.object(service,'_speak',side_effect=RuntimeError('voz no disponible')):
            worker=service.speak('word'); worker.join(2)
        self.assertEqual(service.events.get_nowait(),('playing','word'))
        self.assertEqual(service.events.get_nowait(),('error','voz no disponible'))
        service.close().join(1)
        self.assertIsNone(service.speak('después de cerrar'))

    def test_closing_does_not_wait_for_cleanup(self):
        service=SpeechService(); release=threading.Event(); entered=threading.Event()
        def cleanup():
            entered.set(); release.wait(2)
        with patch.object(service,'_stop_process',side_effect=cleanup):
            worker=service.close()
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(service.closed.is_set())
                self.assertTrue(worker.daemon)
                self.assertTrue(worker.is_alive())
            finally:
                release.set(); worker.join(2)

    def test_poll_is_bounded_and_errors_never_open_a_modal_dialog(self):
        events=queue.Queue()
        for index in range(40): events.put(('error',f'fallo {index}'))
        callbacks=[]
        app=SimpleNamespace(closed=False,speech=SimpleNamespace(events=events),
                            audio_status=Widget(),after=lambda *args:callbacks.append(args))
        app._poll_audio=lambda:ModernEnglishApp._poll_audio(app)
        with patch('gui.app.messagebox.showwarning') as warning:
            app._poll_audio()
            warning.assert_not_called()
        self.assertEqual(events.qsize(),24)
        self.assertEqual(app.audio_status.get(),'Audio no disponible: fallo 15')
        self.assertEqual(len(callbacks),1)
        app.closed=True; app._poll_audio()
        self.assertEqual(events.qsize(),24)
        self.assertEqual(len(callbacks),1)


if __name__=='__main__': unittest.main()
