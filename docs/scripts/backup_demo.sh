#!/bin/zsh
# Back up every demo media file to the Desktop (re-run after new renders; keeps the 2 newest backups).
set -e
ROOT=${0:A:h:h:h}
STAMP=$(date +%Y%m%d-%H%M)
STAGE=$(mktemp -d)/recast-demo-backup-$STAMP
mkdir -p $STAGE/projects
cp -R $ROOT/web/public/demo $STAGE/web-public-demo
cp -R $ROOT/projects/selly-aurum $STAGE/projects/selly-aurum
cp $ROOT/docs/DEMO-SCRIPT.md $STAGE/
cat > $STAGE/README.txt <<TXT
RECAST demo backup ($STAMP)
- web-public-demo/  -> copy back to web/public/demo/ (all videos the site plays: review/, create/, showcase/)
- projects/selly-aurum/ -> copy back to projects/selly-aurum/ (the Studio sample: v0 original, v1 AURUM bag, v2 Romanian, v3 English, v4 Chio)
- Key files to play directly if the laptop/site fails:
    web-public-demo/review/promo-source.mp4      original
    web-public-demo/review/promo-final-v3b.mp4   AURUM, Romanian, sync-3 lips
    web-public-demo/review/promo-final-en.mp4    AURUM, English
    web-public-demo/review/chio-bag.mp4          Chio
    web-public-demo/create/us-3-grwm.mp4         Create: getting ready > the party
- DEMO-SCRIPT.md: the 3-minute flow
TXT
OUT=~/Desktop/recast-demo-backup-$STAMP.zip
ditto -c -k --norsrc --noextattr --keepParent $STAGE $OUT
rm -rf ${STAGE:h}
ls -t ~/Desktop/recast-demo-backup-*.zip | tail -n +3 | xargs -r rm -f
echo $OUT
