import sys

args = [sys.argv[0], '--checkfetch', '--showoutput']
for a in sys.argv[1:]:
    if a == '--beep':
        args.append(a)
sys.argv = args

import RoyalRips
