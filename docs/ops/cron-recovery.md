# 박스 갱신 후 Kitchen Genome cron 복구

2026-12-21 준태님이 병합 동결을 해제했다. 정본 `scripts/kg_crontab.txt`의 8개 작업은 모두 활성 상태이며 `#MERGE-HOLD` 등 주석을 허용하지 않는다. heavy 3개, heavy catchup 1개, extract 1개 외에 daily는 매일 07:00에 실행하고 09:00부터 23:45까지 15분마다 catchup을 실행한다. healthcheck는 매시 17분에 실행한다.

1. 저장소 루트에서 `scripts/kg_cron_restore.sh`로 KG 줄의 차이를 확인한다. 출력에서 변경된 기존 명령과 `GH_TOKEN` 값을 숨긴다. 정본의 daily 줄은 토큰 값 대신 `$(cat /home/box/.secrets/github_token)` 명령 치환만 담는다.
2. 준태님 승인 후에만 `scripts/kg_cron_restore.sh --apply`를 실행한다. 변경이 있으면 먼저 전체 crontab을 `/workspace/kg-db-backup/crontab.bak.kg-restore.<ts>`에 백업한다. 백업에는 다른 프로젝트의 비밀값이 있을 수 있으므로 공유하지 않는다.
3. `scripts/kg_healthcheck.sh`를 수동 실행한다. 정상 cron 출력은 `cron KG=8 missing=0 extra=0 MERGE-HOLD=0/2`이다. daily 날짜는 참고용이며 종료 코드에 영향을 주지 않는다. 종료 코드 0은 정상, 1은 경고(리뷰 1~2회 연속 실패 또는 box 등 터널 외 경로), 2는 심각(cron 불일치, extract/review 4시간 또는 heavy 시작 14시간 초과·로그 누락, 리뷰 3회 이상 연속 실패, missing_key)이다.
4. `missing_key`이면 cron 사용자 홈의 `~/.config/pitchboard/env`에서 `DEEPSEEK_API_KEY`를 export하는지 값 노출 없이 확인한다. `egress=box`이면 터널 상태를 확인하고 폴백 허용 여부를 운영자에게 문의한다.

테스트에서는 `KG_CRONTAB_FILE`을 임시 파일로 지정하면 실제 crontab에 접근하지 않고 백업도 같은 디렉터리에 저장한다. 로그는 `KG_HOME/data_store/logs`에서 읽는다.
