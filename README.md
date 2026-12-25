# Extrator de Áudio de Vídeos

Aplicativo desktop para Windows (Python + Tkinter + FFmpeg) que extrai o áudio de vídeos individuais ou de pastas inteiras em lote.

## Recursos

- **Conversão em lote**: adicione vários vídeos ou selecione uma pasta inteira (com opção de incluir subpastas).
- **Formatos suportados**: `MP3`, `M4A`, `AAC`, `WAV`, `FLAC` e `OGG`.
- **Escolha de qualidade (bitrate)**: `128k`, `192k`, `256k` e `320k` para formatos com compressão (`WAV` e `FLAC` são sem perda).
- **Recorte opcional**: extraia apenas um trecho informando tempo de início e/ou fim (`HH:MM:SS`, `MM:SS` ou segundos).
- **Destino flexível**: salve na mesma pasta de cada vídeo ou em uma pasta de saída escolhida, com proteção contra sobrescrita automática (`_1`, `_2`, ...).
- **Progresso em tempo real e cancelamento**: acompanha o progresso por arquivo e do lote completo, sem travar a janela.

## Requisitos

- Python 3.10+ (testado com Python 3.13 — usa apenas a biblioteca padrão, sem dependências externas).
- `ffmpeg` e `ffprobe` instalados no sistema.

## Como usar

1. **Pelo Windows Explorer**: dê dois cliques em `Iniciar_Extrator.bat`.
2. **Pelo terminal**:
   ```powershell
   python main.py
   ```

## Executar testes

```powershell
python -m unittest discover -s tests -v
```
