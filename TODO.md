# TODO list

- сменить на h265 формат записи видео в comfy
- лучше fcpxml - убрать звук из генерённых видео
- варианты. Ролик создавался полтора часа. Пусть создаёт сразу N вариантов. Даёт несколько draft.mp4 и единый xml с монтажом всего
- доделать задание seed в `docker/render/render.py` (сейчас не передаётся — уходит зашитый в шаблон `RandomNoise` из `comfy/pipeline/*.json`)
- входной промп (добавка к системному)
- ERROR: Generation did not finish within 900.0s (prompt_id=cea5d208-bdde-428f-b67b-cd884fa7fcf1)
- voice.py - model.transcribe .. language = ru