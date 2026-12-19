"""Пакет модулей рендеринга story2video.

render.py — оркестратор и CLI; логика режимов сгруппирована по
артефактам и зависимостям:

- fragments.py — разбор MD-фрагментов (промпты, тайминги, поиск);
- media.py     — ffprobe-пробники (видео/аудио), дроби;
- fcpxml.py    — генерация FCPXML;
- final.py     — финальный монтаж из MP4-фрагментов ({basename}-final.mp4 + FCPXML);
- slideshow.py    — слайдшоу из PNG поверх MP3 с титрами;
- character.py — генерация изображений персонажей;
- image.py     — генерация кадров (Qwen Image);
- edit.py      — редактирование кадров с персонажами (Qwen Image Edit);
- video.py     — генерация видео (LTX i2v / Pika H3 ref2va).
"""
