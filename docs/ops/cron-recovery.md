# 박스 갱신 후 Kitchen Genome cron 복구

2026-12-21 준태님이 병합 동결을 해제했다. 정본 `scripts/kg_crontab.txt`의 8개 작업은 모두 활성 상태이며 `#MERGE-HOLD` 등 주석을 허용하지 않는다. heavy 3개, heavy catchup 1개, extract 1개 외에 daily는 매일 07:00에 실행하고 09:00부터 23:45까지 15분마다 catchup을 실행한다. healthcheck는 매시 17분에 실행한다.

1. 저장소 루트에서 `scripts/kg_cron_restore.sh`로 KG 줄의 차이를 확인한다. 출력에서 변경된 기존 명령과 `GH_TOKEN` 값을 숨긴다. 정본의 daily 줄은 토큰 값 대신 `$(cat /home/box/.secrets/github_token)` 명령 치환만 담는다.
2. 준태님 승인 후에만 `scripts/kg_cron_restore.sh --apply`를 실행한다. 변경이 있으면 먼저 전체 crontab을 `/workspace/kg-db-backup/crontab.bak.kg-restore.<ts>`에 백업한다. 백업에는 다른 프로젝트의 비밀값이 있을 수 있으므로 공유하지 않는다.
3. `scripts/kg_healthcheck.sh`를 수동 실행한다. 정상 cron 출력은 `cron KG=8 missing=0 extra=0 MERGE-HOLD=0/2`이다. 종료 코드 0은 정상, 1은 경고(리뷰 1~2회 연속 실패 또는 box 등 터널 외 경로), 2는 심각(cron 불일치, extract/review 4시간 또는 heavy 시작 14시간 초과·로그 누락, 리뷰 3회 이상 연속 실패, 공급자 차단)이다. 일일 작업도 마지막 실행 결과의 공급자 차단을 반영한다. 잠금 때문에 건너뛴 실행은 이전 차단 사유와 마지막 실행 시각을 지우지 않는다.
4. 수집 기본값은 Astra 6.3 xhigh다. 기존 crontab의 세 작업(extract, daily, daily catchup)이 `KG_AI_ORDER=deepseek`를 넘겨도 auto 모드의 래퍼는 Astra를 사용한다. 운영 crontab과 정본이 다르면 변경 전까지 불일치로 보고한다. 개발 구현과 코드 리뷰는 Astra 6.3 max를 유지한다.
5. `BLOCKED`이면 `reason` 또는 `ai_reason`을 확인한다. heavy는 블록 종료 사유와 별도로 `ai_reason`을 기록한다. 리뷰 재시도 대기 중에는 이전 공급자 차단 사유가 유지된다. `codex_unavailable`이면 CLI 설치와 bubblewrap의 사용자 네임스페이스 사용 가능 여부를, `auth_failed`이면 기존 로그인을 확인한다. 한도나 인증 문제를 해결한 뒤 정상 실행을 확인한다. `STALE`이면 로그 갱신 시각도 확인한다. [격리 조건, 단일 시험 및 명시적 복구 방법](../data/DEEPSEEK_COLLECT_RUNBOOK.md)을 참조한다. DeepSeek를 명시적으로 선택한 경우에만 기존 키와 잔액 상태를 값 노출 없이 확인한다.

테스트에서는 `KG_CRONTAB_FILE`을 임시 파일로 지정하면 실제 crontab에 접근하지 않고 백업도 같은 디렉터리에 저장한다. 로그는 `KG_HOME/data_store/logs`에서 읽는다.
