# 외부 도구

이 저장소의 직접 작성 코드는 MIT입니다. 외부 실행 파일은 저장소와 프로그램 배포 ZIP에 포함하지 않고 최초 실행 때 공식 배포처에서 받습니다. 각 도구의 라이선스는 별도로 적용됩니다.

| 도구 | 용도 | 공식 배포처 및 라이선스 |
| --- | --- | --- |
| yt-dlp | 오디오 다운로드 | https://github.com/yt-dlp/yt-dlp · 소스 Unlicense, 공식 Windows 묶음 실행 파일은 포함 구성요소에 따라 GPLv3+ 등 적용 |
| FFmpeg / FFprobe | 오디오 변환·분석 | https://github.com/yt-dlp/FFmpeg-Builds · 선택한 win64-gpl 빌드는 GPL 계열, 세부 사항은 해당 빌드의 라이선스·소스 안내 참조 |
| Deno | yt-dlp의 JavaScript 처리 | https://github.com/denoland/deno · MIT 및 포함 구성요소별 고지 |
| Python / PyInstaller | 앱 실행·Windows 패키징 | https://www.python.org/ · PSF / https://pyinstaller.org/ · GPL 및 부트로더 예외 |

설치기는 공식 GitHub Release API가 제공하는 SHA-256 digest와 파일 크기를 검사합니다. digest가 없거나 일치하지 않으면 설치하지 않습니다. 다운로드된 도구를 별도 재배포할 때는 각 프로젝트의 소스 제공 및 고지 의무를 확인해야 합니다.
