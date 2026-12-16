T=/tmp/cfv-probe; rm -rf $T; mkdir -p $T
B=/mnt/c/Users/bas07/Documents/ForeverServer/voice-app/steamos
python3 $B/tests/fake_chat.py $T/chat.log 12 & C=$!
for i in $(seq 50); do grep -q READY $T/chat.log 2>/dev/null && break; sleep 0.2; done
python3 $B/backend/xtest_keys.py enter; echo "k1 $?"; sleep 0.5
python3 $B/backend/xtest_keys.py enter escape; echo "k2 $?"; sleep 0.5
python3 $B/backend/xtest_keys.py escape enter; echo "k3 $?"; sleep 1
kill $C; cat $T/chat.log
