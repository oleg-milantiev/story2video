# Render.py

## Video

- сменить на h265 (prores?) формат записи видео в comfy 
- опробовать video 2 video генерацию в pika. Как задавать стиль? Картинками? На сколько простой черновик можно делать?

## Final

- лучше fcpxml - убрать звук из генерённых видео

# Стратегии

- манифест с fps, resolution, orientation, language? Кол-вом вариантов, seed
  - voice.py - model.transcribe .. language = ru
  - реализовать portrait (--portrait в render.py → portrait в адаптеры comfy)
  - реализовать resolution (megapixels: проброс через renderlib → ResolutionSelector в comfy/pipeline/*.json)
  - варианты. Ролик создавался полтора часа. Пусть создаёт сразу N вариантов. Даёт несколько draft.mp4 и единый xml с монтажом всего
- файлы по папкам?

# Хостинг

- собрать докер ящик с voice (gpu), comfy и render пакетом