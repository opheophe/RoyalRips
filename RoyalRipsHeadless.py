import sys

args = [sys.argv[0], '--checkfetch', '--showoutput']
for a in sys.argv[1:]:
    if a in ('--beep', '--nobackup'):
        args.append(a)
sys.argv = args

import RoyalRips
