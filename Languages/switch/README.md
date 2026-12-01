# Nezumiiruka 한국어 UI 번역

스위치판 Nezumiiruka(`nezumiiruka.nro`, deko3d 빌드)의 메뉴를 한국어로 표시하기 위한 번역표와 관리 도구입니다.

## 구성

| 파일 | 설명 |
| --- | --- |
| `Languages/switch/ko.tsv` | 한국어 번역표. 빌드할 때 NRO의 RomFS(`romfs:/translations/ko.tsv`)에 들어갑니다. |
| `Languages/switch/ignore.txt` | 일부러 번역하지 않는 소스 문자열 목록 (파일 이름, 설정 키, 크래시 로그, 버튼 이름 등) |
| `Tools/switch-translation/tsvtool.py` | 번역표 검사(`check`)와 새 문자열 추출(`extract`) 도구 |
| `Tools/switch-translation/verify_nro.py` | 빌드된 NRO 검사 (libnx LNY2 표식, RomFS 안의 번역표가 저장소 파일과 같은지) |
| `Source/Core/DolphinSwitch/TranslationSwitch.*` | 번역표를 읽어 화면에 적용하는 코드 |

## 번역이 적용되는 곳

- **게임 목록·설정 등 셸 메뉴(borealis):** 모든 라벨이 `Label::setText`를 거치므로, 빌드할 때 borealis의 `label.cpp` 사본에 번역 필터를 끼워 넣습니다(`Externals/borealis/CMakeLists.txt`). 서브모듈 원본은 건드리지 않습니다.
- **스위치 키보드:** 머리말·안내 문구도 같은 방식으로 번역합니다(`switch_ime.cpp` 사본).
- **게임 중 일시정지 메뉴(ImGui):** 화면에 표시할 내용을 만드는 `PauseMenu::Publish()`에서 번역하고, 본체의 한국어 시스템 폰트(`PlSharedFontType_KO`)를 메뉴 폰트에 병합합니다.
- **화면 메시지(OSD):** 메시지가 등록될 때 번역하고, OSD 폰트에도 한국어 시스템 폰트를 병합합니다.

게임 제목, 치트 이름, 세이브 이름, 도전 과제 제목·설명, 파일 이름 같은 데이터는 번역되지 않도록 보호합니다(`SwitchTranslation::Verbatim`).

## 번역표 형식

```
컨텍스트<TAB>원문<TAB>번역<TAB>메모
```

- 원문은 코드의 영어 문장과 **정확히** 같아야 합니다. 줄바꿈은 `\n`, 탭은 `\t`, 역슬래시는 `\\`로 씁니다.
- 컨텍스트는 참고용(처음 나온 소스 파일)이고, 조회에는 원문만 씁니다.
- 원문의 `{}`는 코드가 채워 넣는 값입니다. 번역에서는 `{}`가 값을 순서대로, `{0}`, `{1}` …이 값을 위치로 가져옵니다. 원문의 값은 모두 써야 합니다.
  - 예: `Exported {} saves to {}` → `{1}에 세이브 {0}개를 내보냈습니다`
- 값이 들어간 문장은 코드가 영어로 완성한 뒤 패턴으로 맞춰서 번역합니다. 번역문으로 포맷을 다시 돌리지 않기 때문에 번역표에 실수가 있어도 앱이 멈추지 않고, 최악의 경우 영어 그대로 보입니다.
- 메모 열:
  - `number`: 값 자리에 숫자만 들어갈 때만 맞춥니다. (`Wii Remote {}`가 `Wii Remote profiles`를 잘못 잡지 않게 합니다)
  - `text`: 영문 글자가 적은 짧은 패턴(기본은 숫자만 맞춤)이 글자도 잡도록 허용합니다.
  - `composed`, `pattern`: 코드에서 이어 붙여 만드는 문장이라 소스에 그대로는 없다는 표시입니다(검사용 메모).
- 번역 칸이 비어 있으면 무시됩니다.

## 다시 빌드하지 않고 번역 고치기

SD 카드의 `switch/nezumiiruka/Translations/ko.tsv`에 바꾸고 싶은 줄만 같은 형식으로 넣으면, 내장 번역보다 우선 적용됩니다. 파일 전체를 복사할 필요는 없습니다. (전체를 복사해 두면 나중에 새 빌드에서 고쳐진 번역이 덮여 버리니, 바꾼 줄만 넣는 것을 권장합니다.)

## 영어로 보기

설정 → 일반 → 인터페이스 → **언어**에서 `English`를 고르면 원래 영어 메뉴로 돌아갑니다. 메뉴를 다시 열면 바뀐 언어로 표시됩니다. (`Dolphin.ini`의 `[Switch] Language = ko|en`)

## 검사

```sh
python3 Tools/switch-translation/tsvtool.py check      # 자리표시자·이스케이프·중복 검사, 미번역 개수
python3 Tools/switch-translation/tsvtool.py extract    # 번역도 무시 목록도 아닌 새 UI 문자열 목록
```

GitHub Actions(`.github/workflows/build-switch-ko.yml`)가 빌드 전에 `check`를, 빌드 후에 `verify_nro.py`를 실행합니다.

## 새 Nezumiiruka 버전에 맞추기

1. 업스트림 새 태그를 받아 이 브랜치의 커밋을 옮깁니다(리베이스 또는 체리픽).
2. `tsvtool.py extract --tsv`로 새로 생기거나 바뀐 문자열을 확인해 `ko.tsv`에 번역을 추가합니다. UI가 아닌 문자열은 `ignore.txt`에 넣습니다.
3. `tsvtool.py check`가 오류 없이 끝나는지 확인합니다.
4. borealis의 `Label::setText`나 `createSwkbdBaseConfig`가 바뀌면 CMake 단계에서 "translation hook" 오류로 멈추므로, `Externals/borealis/CMakeLists.txt`의 치환 문구를 새 소스에 맞게 고칩니다.

## 참고

- 내장 업데이터(설정 → 정보 → 업데이트)는 공식 영어판 `nezumiiruka.nro`를 내려받아 이 빌드를 덮어씁니다. 한국어판을 계속 쓰려면 **시작할 때 업데이트 확인**을 꺼 두세요.
- 번역 문체: 닌텐도 한국어 공식 용어(Wii 리모컨, 눈차크, 센서 바, 잡는 방법/순서 변경, TV 모드·휴대 모드)를 따르고, 안내문은 "~합니다/~해 주세요"체로 통일했습니다.
