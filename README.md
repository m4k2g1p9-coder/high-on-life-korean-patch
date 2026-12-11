# High on Life 한글패치

Windows용 Steam판 **High on Life**(본편과 DLC *High on Knife*)의 대사, 메뉴, 자막, 게임 속 영상을 한국어로 바꾸는 비공식 팬 번역입니다.

**[한글패치 v1.0 ZIP 다운로드](https://github.com/m4k2g1p9-coder/high-on-life-korean-patch/releases/download/v1.0/High-on-Life-Korean-Patch-v1.0.zip)**

## 설치와 실행

Windows, Steam판 High on Life(빌드 12527950), Python 3.8 이상이 필요합니다.

1. 게임을 완전히 종료하고 ZIP 전체를 한 폴더에 풉니다.
2. `설치.bat`을 실행합니다. 설치기가 Steam 라이브러리에서 게임 폴더를 찾습니다. 경로를 묻는 경우 Steam의 **관리 → 로컬 파일 탐색**으로 연 폴더 경로를 입력하세요. 그 폴더를 배치 파일에 끌어다 놓아도 됩니다.
3. 게임을 실행하고 설정에서 언어를 **English**로 둡니다.
4. 음성 대사 자막과 영상 자막은 게임 설정에서 자막을 켜야 보입니다. 게임 기본값은 꺼짐입니다.

설치기는 원본 pak(`Oregon-WindowsNoEditor.pak`)에서 대상 파일 837개를 꺼내 SHA-256을 확인합니다. 그다음 차분을 적용해 `Oregon\Content\Paks\Oregon-WindowsNoEditor_KO_P.pak`(약 450MB)을 만듭니다. 원본 pak은 건드리지 않습니다. Steam 업데이트로 대상 파일이 달라지면 **게임 버전이 다름** 메시지와 함께 설치가 중단됩니다. 설치 중에는 메모리를 1GB 정도 씁니다.

## 검사와 제거

압축을 푼 폴더에서 `py -3 install.py check`를 실행하면 원본의 대상 파일과 설치된 패치 pak을 확인합니다. Steam 자동 검색 대신 경로를 지정하려면 명령 뒤에 `"D:\SteamLibrary\steamapps\common\HighOnLife"`처럼 추가하세요. `py` 런처가 없는 경우 `python install.py check`를 사용하세요.

게임을 종료하고 `제거.bat`을 실행하면 설치 시 추가한 `Oregon-WindowsNoEditor_KO_P.pak` 한 파일을 삭제합니다. 같은 파일을 직접 삭제해도 됩니다.

## 번역 범위

- 본편·DLC의 스토리 대사, 메뉴, UI, 아이템, 선택지, 포럼 등 텍스트 35,333개. 말투는 화자와 듣는 사람의 관계에 맞춰 검수했습니다.
- 게임 속 TV·광고·영화 영상 86편의 대화 자막 5,527줄. 영상 음원에 자막 시점을 넣어 게임 자체 자막으로 표시합니다.
- 진행에 쓰이는 아이템 그림 속 글자(전당표, 키 카드, 영수증, 배송 통지서 등) 18종.
- 무전 화자 이름 등 게임 코드 안에 들어 있던 문구.

영어로 남는 것:
- 벽 포스터·간판 같은 배경 그림 속 글자
- 극장에서 보는 Demon Wind 영화 본편 대사. 관객 세 명의 해설은 번역했지만, 영화 대사 자막은 해설 자막과 겹치지 않게 넣지 않았습니다.
- 서버가 보내는 문구

`translation` 폴더에 번역문(`text`), 영상 자막 SRT(`movie_subtitles`), 용어집이 있습니다.

## 글꼴

게임 글꼴 52종에 **Noto Sans KR**의 한글 글리프를 합칩니다. Noto Sans KR은 SIL Open Font License 1.1을 따릅니다. [라이선스 전문](licenses/OFL.txt)

## 차분 재생성

Steam 원본 pak과 완성된 한글패치 pak을 가지고 있다면, 저장소 루트에서 다음 명령으로 새 차분 폴더를 만들 수 있습니다.

```bat
py -3 -I -S -B tools\make_diff.py "경로\Oregon-WindowsNoEditor.pak" "경로\Oregon-WindowsNoEditor_KO_P.pak" patch_rebuilt
```

이 패치는 Squanch Games와 무관한 팬 번역입니다. 번역이나 설치 문제는 화면 또는 오류 메시지와 함께 제보해 주세요. [Issues](https://github.com/m4k2g1p9-coder/high-on-life-korean-patch/issues)
