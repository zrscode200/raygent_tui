import type { ThemeColors } from './theme.js'

const LOGO_ART = [
  '██████╗  █████╗ ██╗   ██╗ ██████╗ ███████╗███╗   ██╗████████╗',
  '██╔══██╗██╔══██╗╚██╗ ██╔╝██╔════╝ ██╔════╝████╗  ██║╚══██╔══╝',
  '██████╔╝███████║ ╚████╔╝ ██║  ███╗█████╗  ██╔██╗ ██║   ██║   ',
  '██╔══██╗██╔══██║  ╚██╔╝  ██║   ██║██╔══╝  ██║╚██╗██║   ██║   ',
  '██║  ██║██║  ██║   ██║   ╚██████╔╝███████╗██║ ╚████║   ██║   ',
  '╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝    ╚═════╝ ╚══════╝╚═╝  ╚═══╝   ╚═╝   '
]

const ARMILLARY_ORB_64: RichArt = [
  [['', '                          '], ['primary', '⣀⡰'], ['muted', '⠂⠉⠉⡷'], ['primary', '⠢⠤'], ['muted', '⡄']],
  [['', '                        '], ['muted', '⡀⠁'], ['', ' '], ['primary', '⡇'], ['muted', '⢠⢐'], ['', ' '], ['primary', '⡇'], ['', '  '], ['muted', '⢑'], ['primary', '⠒'], ['muted', '⠲'], ['primary', '⠤⠤⣄⣀']],
  [['', '                    '], ['primary', '⠠'], ['muted', '⠐⠊⡡'], ['', '   '], ['primary', '⡇'], ['muted', '⠸⢰⡀⣇⣀'], ['', ' '], ['muted', '⠈⠘⠛'], ['', ' '], ['primary', '⠰'], ['', ' '], ['primary', '⢬⣉⡒⠦⣀']],
  [['', '                '], ['muted', '⣀'], ['', '    '], ['muted', '⣂⡥⠖⠚⢉⡉⠤⠵'], ['label', '⢼'], ['muted', '⠏'], ['primary', '⠂'], ['muted', '⠐⠒⠒'], ['', '      '], ['primary', '⠈'], ['muted', '⠁'], ['primary', '⠒'], ['muted', '⢄'], ['primary', '⡙⠢⣄']],
  [['', '                   '], ['primary', '⠒⠋'], ['', '   '], ['muted', '⠉'], ['', '   '], ['primary', '⣀'], ['label', '⣼'], ['muted', '⣁⣀⣀'], ['primary', '⠶⣶⠒'], ['muted', '⠲⠦⠤⣄'], ['', '   '], ['muted', '⢄'], ['', ' '], ['primary', '⢙⠲'], ['', ' '], ['primary', '⠑⢦⡀']],
  [['', '             '], ['primary', '⣁⡤⢖⣺'], ['muted', '⠯⠿⠤⠤'], ['primary', '⠤⠶⠶⢤⣤'], ['muted', '⣤'], ['primary', '⡌'], ['', ' '], ['primary', '⠎'], ['muted', '⣛'], ['primary', '⣿⡮⠷'], ['muted', '⠾'], ['primary', '⠓⠶'], ['muted', '⠟⠛'], ['primary', '⠒⠒⠲⢄'], ['muted', '⡀'], ['', '  '], ['muted', '⠐⠎'], ['primary', '⠓⢄⠙'], ['muted', '⣦']],
  [['', '          '], ['muted', '⡠'], ['primary', '⢀⡼⣷⠞⠁'], ['muted', '⣀⣀⣀⣀⣀⣀'], ['primary', '⣠⠔'], ['muted', '⡯'], ['primary', '⡢'], ['', ' '], ['muted', '⢍⠳'], ['primary', '⠚⠉'], ['', '  '], ['muted', '⢐'], ['primary', '⣀⢠⡠'], ['muted', '⠌⠉⠉⣀'], ['', '    '], ['muted', '⡄'], ['', '   '], ['primary', '⠌⢦⡈'], ['muted', '⠽'], ['primary', '⢄']],
  [['', '         '], ['muted', '⢒'], ['primary', '⡰⣾'], ['muted', '⣰'], ['primary', '⠃'], ['muted', '⡠⠂'], ['', '  '], ['muted', '⠤'], ['', ' '], ['primary', '⠐'], ['muted', '⡪'], ['primary', '⠤'], ['muted', '⡀⢈⠠⠒⠁'], ['primary', '⣀'], ['label', '⣼'], ['muted', '⣶⡊'], ['primary', '⠙⠲⢄⡐⠝'], ['muted', '⢿⣍'], ['', '   '], ['muted', '⢂'], ['', ' '], ['muted', '⡐'], ['', ' '], ['muted', '⠂'], ['', ' '], ['muted', '⠐'], ['', ' '], ['muted', '⢆'], ['primary', '⠻'], ['', '  '], ['primary', '⢆']],
  [['', '       '], ['muted', '⢠'], ['', ' '], ['primary', '⣼'], ['muted', '⠍⣯'], ['primary', '⣼'], ['muted', '⠈'], ['', ' '], ['muted', '⢀'], ['primary', '⣀'], ['muted', '⠄⢄⡁⠊'], ['', ' '], ['muted', '⠜⠔⡉⡠⠑⠉'], ['label', '⣀'], ['warn', '⢼'], ['muted', '⡝⢓⠚⠓'], ['primary', '⠒⠯'], ['muted', '⡍⣜⣽⡆'], ['', '  '], ['primary', '⠈⢃'], ['muted', '⠑⡌⠌'], ['', '  '], ['muted', '⠘⡌'], ['primary', '⢁'], ['muted', '⢻'], ['primary', '⡀'], ['muted', '⢩⣧']],
  [['', '      '], ['muted', '⠠'], ['', ' '], ['primary', '⠰'], ['muted', '⡇⠐'], ['primary', '⢸⢺'], ['', '    '], ['muted', '⠢'], ['', ' '], ['muted', '⠈'], ['', ' '], ['muted', '⠐⣠⠔⠋'], ['', ' '], ['muted', '⠔'], ['', ' '], ['muted', '⣐'], ['label', '⣾'], ['muted', '⡭'], ['primary', '⠤⠤⠬⣄⡀'], ['', ' '], ['primary', '⠱'], ['muted', '⡇⠣⠐⠢'], ['', ' '], ['muted', '⠐⡆⠸⡀⠐'], ['', '  '], ['muted', '⠐⡄'], ['primary', '⠂⠣'], ['', '  '], ['primary', '⠆']],
  [['', '     '], ['primary', '⢀'], ['muted', '⠋⡈'], ['primary', '⣨⠛⡄'], ['muted', '⢉'], ['primary', '⢫⣇'], ['muted', '⢂'], ['primary', '⢈'], ['muted', '⠈'], ['', ' '], ['muted', '⡐'], ['primary', '⡁'], ['muted', '⣡⡺⠡'], ['primary', '⠒⠚'], ['muted', '⢋'], ['primary', '⣉'], ['muted', '⣛'], ['label', '⡛'], ['warn', '⣿'], ['label', '⡶⢦'], ['muted', '⣤⣀⣀'], ['primary', '⠉⠢'], ['', ' '], ['primary', '⡏'], ['muted', '⢹⢘'], ['', ' '], ['primary', '⡅'], ['', ' '], ['primary', '⣇'], ['', ' '], ['primary', '⣧'], ['muted', '⢁'], ['', '   '], ['muted', '⢹'], ['', ' '], ['muted', '⠉⡒⠌⠛']],
  [['', '     '], ['muted', '⠖⠐'], ['primary', '⢠'], ['muted', '⠧⠦'], ['', '  '], ['primary', '⠌⢾'], ['muted', '⣆'], ['', '  '], ['muted', '⠂'], ['', ' '], ['muted', '⣴'], ['primary', '⠋'], ['muted', '⣠⠔⠊'], ['primary', '⡡⠋'], ['muted', '⠡'], ['label', '⠬'], ['warn', '⠷⢿'], ['label', '⡿'], ['muted', '⠷'], ['', '   '], ['muted', '⠭⣐⣠'], ['primary', '⠇'], ['muted', '⠸⢈⢠⠏⠢⣷⡗⠸⢰'], ['', '    '], ['muted', '⡄'], ['', '      '], ['muted', '⡄']],
  [['', '   '], ['muted', '⡀'], ['', '   '], ['primary', '⣸'], ['', ' '], ['muted', '⣓⣀'], ['primary', '⠃'], ['', ' '], ['muted', '⢀'], ['primary', '⢚'], ['muted', '⢦⠁⢡'], ['primary', '⡿⠁⡜'], ['muted', '⠑'], ['', ' '], ['muted', '⡜⣠'], ['label', '⠛⣛'], ['warn', '⣛⣻⣛⣛⣛'], ['label', '⣛'], ['muted', '⡻'], ['label', '⣃'], ['muted', '⡀'], ['', ' '], ['primary', '⣽'], ['muted', '⢀'], ['', '  '], ['muted', '⢈⢓'], ['', ' '], ['primary', '⡇'], ['', ' '], ['muted', '⡞⠘'], ['', '    '], ['primary', '⡇'], ['muted', '⣀⣐⣒⡒⢒⠉⡀⡀']],
  [['', '  '], ['muted', '⢀⣁⣀⣀'], ['', ' '], ['primary', '⣇'], ['', ' '], ['muted', '⡿'], ['primary', '⠈'], ['muted', '⢌⢠'], ['', ' '], ['muted', '⠡⡱⣥⡿⢡'], ['primary', '⢰⣇'], ['muted', '⡆'], ['label', '⣠'], ['muted', '⢸'], ['label', '⣿'], ['warn', '⣬⣭⣭⣭⣭⣭⣭⣭⣥'], ['muted', '⣽'], ['label', '⣵'], ['muted', '⣰⢇⠤'], ['', ' '], ['primary', '⡄⣥'], ['', ' '], ['muted', '⠹⣡⣷'], ['primary', '⡇'], ['', '     '], ['primary', '⡠'], ['muted', '⠦⣤⣄⣘⢨'], ['', ' '], ['muted', '⡅⡅']],
  [['', '  '], ['muted', '⠆'], ['', ' '], ['muted', '⠒'], ['primary', '⠒'], ['muted', '⢒⣛⠛'], ['primary', '⠷'], ['', ' '], ['muted', '⠖⠒⠒⡴'], ['warn', '⠐'], ['muted', '⠎'], ['primary', '⣽'], ['label', '⢾⡸⣿'], ['muted', '⠺'], ['label', '⣿⢾⣿'], ['warn', '⠿'], ['label', '⣿⣾⣿'], ['warn', '⣿⣿'], ['label', '⣿'], ['warn', '⢶⠾⣿'], ['label', '⣿'], ['muted', '⢟'], ['label', '⠾⠶⠷⢶⡿'], ['muted', '⠶⠶'], ['label', '⡿⡿'], ['primary', '⠠⣶'], ['', '    '], ['muted', '⡿'], ['', '   '], ['muted', '⠅⠰'], ['', '  '], ['muted', '⠃']],
  [['', '  '], ['muted', '⠃⡔'], ['primary', '⠒⠒'], ['', ' '], ['primary', '⡅'], ['muted', '⡌'], ['primary', '⡙'], ['', ' '], ['muted', '⡍⡀⡘⠁'], ['primary', '⣠⠐'], ['muted', '⢊'], ['primary', '⠓⣝⢿'], ['muted', '⡀'], ['label', '⠙⡌⢿'], ['muted', '⣌'], ['warn', '⢻⣟⣿⣿⣿⣿⣿⣋'], ['label', '⡿'], ['muted', '⢋⡜⠉'], ['', '  '], ['primary', '⣽'], ['muted', '⣯'], ['', '  '], ['muted', '⣻'], ['primary', '⠃'], ['', ' '], ['primary', '⢻'], ['muted', '⣁'], ['', '  '], ['muted', '⢀⡃'], ['', '  '], ['muted', '⢀⡀⠈⢀⠃']],
  [['', '   '], ['muted', '⠄'], ['', '   '], ['muted', '⣧'], ['', ' '], ['muted', '⢷⠠⠄⠄⠤'], ['primary', '⢠'], ['', '  '], ['muted', '⣀⡖'], ['primary', '⢠⠉⠳⣦⡀'], ['', ' '], ['muted', '⠛⠙⠧⣤'], ['label', '⠿⠿⣦⣴⠛'], ['primary', '⠠'], ['', '   '], ['primary', '⠔'], ['', ' '], ['muted', '⡽'], ['primary', '⢋'], ['', ' '], ['primary', '⣦⠃'], ['', '  '], ['muted', '⡄'], ['primary', '⣯'], ['muted', '⠆'], ['', ' '], ['muted', '⠸'], ['', '   '], ['muted', '⠤']],
  [['', '    '], ['muted', '⠙⡐'], ['', ' '], ['muted', '⢹'], ['', ' '], ['muted', '⢸⡐'], ['', '  '], ['muted', '⢒'], ['primary', '⢸'], ['muted', '⡃'], ['', ' '], ['muted', '⣀⢀⠜'], ['', ' '], ['muted', '⢀'], ['', ' '], ['primary', '⠙⢶⣌'], ['muted', '⡒'], ['label', '⢦⣿'], ['warn', '⣿'], ['label', '⣿⠞'], ['muted', '⢡⠘⠁⠠'], ['', '  '], ['muted', '⣰'], ['primary', '⠿⣡⠃⡼⠃'], ['', ' '], ['muted', '⢘'], ['', '  '], ['primary', '⢸'], ['muted', '⢰⢠'], ['primary', '⠃'], ['muted', '⡀'], ['primary', '⡸'], ['muted', '⡃'], ['', ' '], ['muted', '⡊']],
  [['', '     '], ['muted', '⢃⠠'], ['', ' '], ['primary', '⢏'], ['muted', '⠉⢏'], ['', '  '], ['muted', '⡄'], ['primary', '⢸'], ['muted', '⡇'], ['', ' '], ['muted', '⠠⠰'], ['primary', '⣄'], ['', ' '], ['muted', '⠒'], ['', '   '], ['primary', '⠈⠛⢶'], ['muted', '⣼'], ['label', '⡫'], ['muted', '⢥⡒'], ['', '  '], ['primary', '⣠'], ['muted', '⣔⢚'], ['primary', '⠻'], ['muted', '⠥⠒'], ['primary', '⣡⠞'], ['', '  '], ['muted', '⡩⠁⡇'], ['', ' '], ['primary', '⣸⢨'], ['muted', '⠈'], ['', ' '], ['primary', '⢰'], ['muted', '⡉'], ['', ' '], ['muted', '⡈']],
  [['', '     '], ['muted', '⠈⡄⠥'], ['primary', '⠈'], ['muted', '⡄⠈'], ['primary', '⢧'], ['', ' '], ['muted', '⢡⠈⣯'], ['', '   '], ['primary', '⢈⠓⢤⡀'], ['', ' '], ['muted', '⠃'], ['', '   '], ['muted', '⠨⢙⠓⢬⣕⣀'], ['', ' '], ['primary', '⣠'], ['muted', '⣤⠔⢚'], ['primary', '⡵⠃'], ['', ' '], ['muted', '⠠⠂'], ['', ' '], ['muted', '⢀⠇'], ['primary', '⣠⢣'], ['muted', '⠏⡄'], ['primary', '⣰⠆'], ['muted', '⡄⡠']],
  [['', '      '], ['muted', '⠐'], ['', ' '], ['muted', '⢂⠘'], ['primary', '⢆'], ['', ' '], ['muted', '⢢⠐'], ['', ' '], ['muted', '⢸'], ['primary', '⣆'], ['', ' '], ['muted', '⠁⠲'], ['', '   '], ['muted', '⠤'], ['', '   '], ['primary', '⠐'], ['muted', '⠈⠑'], ['', '    '], ['muted', '⠚⠓⠦'], ['primary', '⢵'], ['muted', '⣉'], ['', ' '], ['muted', '⠒'], ['', '   '], ['muted', '⢀⡾⠚'], ['primary', '⡱'], ['muted', '⠃'], ['', ' '], ['primary', '⠼'], ['muted', '⠃'], ['', ' '], ['primary', '⠐']],
  [['', '       '], ['muted', '⠈⢄⢩⠈'], ['primary', '⠣'], ['muted', '⡋'], ['primary', '⠳'], ['muted', '⡈⣄⢹'], ['primary', '⡣⣄'], ['muted', '⣀'], ['', ' '], ['muted', '⠘⠁⠑'], ['primary', '⠒'], ['muted', '⠈'], ['', ' '], ['muted', '⢁⣲'], ['label', '⣬'], ['muted', '⡓⠢⠤'], ['', '      '], ['muted', '⢂⠭'], ['primary', '⠍⠉'], ['muted', '⣁'], ['', ' '], ['muted', '⢤⠊⡠⢁'], ['primary', '⠮'], ['muted', '⢁⢈⠌']],
  [['', '         '], ['primary', '⠠'], ['muted', '⠁⢀⠈'], ['primary', '⠢⡈⠦⡀⠌⠪'], ['muted', '⠟'], ['primary', '⠭'], ['muted', '⢕⣒⣒'], ['primary', '⠒'], ['muted', '⠛'], ['primary', '⢉'], ['muted', '⣭'], ['label', '⣿'], ['warn', '⣿'], ['label', '⣿'], ['muted', '⠟⠑⠦⠤'], ['', ' '], ['muted', '⣀⡒⠂'], ['', ' '], ['muted', '⠐⠒⣂'], ['', '   '], ['primary', '⢂⡰'], ['muted', '⠋⠔⠠']],
  [['', '          '], ['muted', '⠘'], ['', ' '], ['muted', '⡑⠢⠈⠲'], ['primary', '⠈'], ['muted', '⡲'], ['primary', '⢅'], ['muted', '⡒'], ['', '   '], ['muted', '⡉'], ['primary', '⠉⠉⢉'], ['muted', '⠉⠴'], ['label', '⣾'], ['muted', '⣿'], ['', '       '], ['muted', '⠉⠉⢉'], ['', ' '], ['muted', '⠈'], ['', ' '], ['primary', '⣈⠐⢉'], ['', ' '], ['muted', '⡁⠊']],
  [['', '              '], ['muted', '⠁'], ['primary', '⠣'], ['muted', '⢄'], ['', '  '], ['muted', '⠉'], ['primary', '⠒⠤'], ['', '       '], ['label', '⢹⣿'], ['', '     '], ['muted', '⣀⠠⠔'], ['primary', '⠈'], ['', ' '], ['primary', '⣠⠴⠘⠁'], ['muted', '⠔⠅⠈']],
  [['', '                 '], ['muted', '⠘⠐⢦'], ['primary', '⡄'], ['', '  '], ['muted', '⠒'], ['primary', '⠒'], ['muted', '⠶⠶'], ['primary', '⠶⢶'], ['label', '⢾⠿'], ['muted', '⠶⠖⠒⠊⢁'], ['', '  '], ['muted', '⡶'], ['primary', '⠖⠘']],
  [['', '                     '], ['muted', '⠌'], ['primary', '⢠'], ['', '   '], ['muted', '⢘'], ['', ' '], ['muted', '⢸'], ['warn', '⢸'], ['muted', '⡇'], ['', '   '], ['muted', '⡔⣁']],
  [['', '                       '], ['muted', '⠦⠤⢄'], ['', ' '], ['primary', '⠐⠚'], ['label', '⢾'], ['', '  '], ['muted', '⣠⠤'], ['', '  '], ['muted', '⠜']]
]

const ARMILLARY_ORB_48: RichArt = [
  [['', '                   '], ['muted', '⣀⡴⠊⠉⡱⠲⢤']],
  [['', '                 '], ['muted', '⡀⠌'], ['', ' '], ['muted', '⡟'], ['', '  '], ['muted', '⠯'], ['', ' '], ['muted', '⠨⣉⣑'], ['primary', '⠒'], ['muted', '⠦⢤'], ['primary', '⣀']],
  [['', '               '], ['muted', '⠊'], ['', ' '], ['muted', '⢐⣠⠤⠧⣍'], ['label', '⣧'], ['muted', '⣵⢆⣀'], ['', ' '], ['muted', '⠉⠊'], ['primary', '⠁⠒⠬⣙⠢⣄']],
  [['', '              '], ['muted', '⢠'], ['primary', '⠔'], ['muted', '⠊⠁'], ['', '    '], ['label', '⡯'], ['', ' '], ['primary', '⢀⣀⡀'], ['muted', '⣀'], ['', '    '], ['muted', '⡀⠑'], ['primary', '⢦⡑⢄']],
  [['', '          '], ['primary', '⢀'], ['muted', '⡤⣶⣶⣄⣀⣠'], ['primary', '⣤⣀⣀⡔⠋⠟'], ['muted', '⣶⣓'], ['primary', '⢬⠥⢤'], ['muted', '⠶⠿⠦'], ['primary', '⢄'], ['muted', '⠈'], ['', '  '], ['muted', '⠄'], ['primary', '⢦⠑'], ['muted', '⢄']],
  [['', '        '], ['muted', '⢈'], ['primary', '⣼⡷⠊'], ['muted', '⣁⣀⣀⣀⣀'], ['primary', '⠴'], ['muted', '⣮⠤⢙'], ['primary', '⠲⠚⠉'], ['', ' '], ['muted', '⣀'], ['primary', '⢀'], ['muted', '⣀'], ['', '         '], ['primary', '⠳⡈'], ['muted', '⢣⡀']],
  [['', '       '], ['muted', '⣠'], ['primary', '⣾'], ['muted', '⡜'], ['', ' '], ['muted', '⠂'], ['', ' '], ['muted', '⠠⢄'], ['primary', '⢐'], ['muted', '⠥⡄'], ['', ' '], ['primary', '⠐'], ['muted', '⢁⡤'], ['label', '⣶'], ['muted', '⡊'], ['primary', '⠙⠢'], ['muted', '⣀'], ['primary', '⠙'], ['muted', '⣧'], ['', '   '], ['primary', '⡀'], ['muted', '⡀'], ['', '  '], ['muted', '⠐⡐'], ['primary', '⡘'], ['', ' '], ['muted', '⢳'], ['primary', '⡀']],
  [['', '      '], ['primary', '⢠⠇'], ['muted', '⢽⡷'], ['', '  '], ['muted', '⠄'], ['', ' '], ['muted', '⠤⠁'], ['', '  '], ['muted', '⡤'], ['', ' '], ['muted', '⡁⠤'], ['label', '⣯'], ['muted', '⠩'], ['primary', '⠉⠉⠑'], ['muted', '⢥⡼⠇'], ['', '  '], ['muted', '⠡⠰⡄'], ['', '  '], ['muted', '⠱'], ['', ' '], ['muted', '⠹'], ['', ' '], ['muted', '⠷']],
  [['', '     '], ['muted', '⠁⢹⡄⠹⣿'], ['', '   '], ['muted', '⠁'], ['', '  '], ['muted', '⡴⣋⣠⣬⣤'], ['label', '⣴'], ['warn', '⣟'], ['muted', '⡛⠉'], ['primary', '⠓⠦⡀'], ['muted', '⢫⢨⠨⠠'], ['', ' '], ['primary', '⡇'], ['muted', '⢡'], ['', '   '], ['muted', '⢣⠩⢁'], ['', ' '], ['muted', '⣇']],
  [['', '    '], ['muted', '⡂'], ['', ' '], ['muted', '⣞⡘'], ['', ' '], ['primary', '⢸'], ['muted', '⣇⠐'], ['', '  '], ['primary', '⢀⡞'], ['muted', '⢁⠤'], ['primary', '⢀'], ['muted', '⠖⣒'], ['label', '⣦'], ['warn', '⣿'], ['label', '⣝'], ['muted', '⠓⠒⣆'], ['', ' '], ['muted', '⢺⢘'], ['', ' '], ['primary', '⢸'], ['', ' '], ['muted', '⣧⢸'], ['', '   '], ['muted', '⠐⡀'], ['', '    '], ['muted', '⡀']],
  [['', '     '], ['primary', '⢸'], ['muted', '⠃⡄'], ['', '  '], ['muted', '⠹⣆'], ['', ' '], ['muted', '⣰⠏⡐'], ['primary', '⠁'], ['muted', '⡀⢡'], ['label', '⠖'], ['muted', '⡶'], ['label', '⢾'], ['warn', '⠿⠶'], ['label', '⠶'], ['muted', '⣦'], ['', ' '], ['muted', '⠉'], ['primary', '⡇'], ['', '  '], ['muted', '⠱'], ['', ' '], ['muted', '⡏⢰'], ['', '    '], ['muted', '⡇'], ['', '  '], ['muted', '⠤']],
  [['', '  '], ['muted', '⣀⣀⡀⣌⢠⠏⢄'], ['', '  '], ['muted', '⠩⣤'], ['primary', '⠏'], ['muted', '⢰'], ['primary', '⡇'], ['muted', '⢠⣵'], ['label', '⣯'], ['warn', '⣼⣽⣿⣭⣭⣭'], ['label', '⣬⣧'], ['muted', '⣼⢡'], ['', ' '], ['muted', '⣄'], ['primary', '⡅'], ['muted', '⠹⣧⡾'], ['', '    '], ['primary', '⡡'], ['muted', '⠭⣭⡑⡁'], ['', ' '], ['muted', '⡁']],
  [['', ' '], ['muted', '⢐'], ['', ' '], ['muted', '⠒⠒⣟⣛⠆⠐⠂⣲⠚⠪'], ['primary', '⣷'], ['label', '⡞⣗⢻'], ['muted', '⣿'], ['label', '⣿'], ['warn', '⢿⣛⣿⣿⣟⣛⣻'], ['label', '⣿⢓⡻⠟⣺'], ['muted', '⡗⠒⣿'], ['label', '⠇'], ['primary', '⣶'], ['', '   '], ['muted', '⡏'], ['', '   '], ['muted', '⡂']],
  [['', ' '], ['muted', '⠈⠆⠉⠁⠷⢠⡁⠤'], ['', '  '], ['muted', '⠴⠉⠌'], ['primary', '⠺⣿'], ['muted', '⡈⠃⢻'], ['label', '⣬⡿⠿⣿⠿⢿⡽'], ['primary', '⠁'], ['muted', '⠏'], ['', '  '], ['primary', '⢿'], ['muted', '⡇'], ['', ' '], ['primary', '⡟'], ['', ' '], ['muted', '⠹⡥'], ['', '    '], ['muted', '⠠'], ['', '  '], ['muted', '⠄']],
  [['', '   '], ['muted', '⢄'], ['', ' '], ['primary', '⢸'], ['', ' '], ['muted', '⡇⡃⢀⢁'], ['primary', '⡆'], ['', ' '], ['muted', '⠚⢰'], ['', ' '], ['primary', '⠙⢦⡁'], ['muted', '⢁⣙'], ['label', '⣿'], ['warn', '⣿'], ['label', '⣿⠟'], ['', ' '], ['muted', '⠁'], ['', ' '], ['muted', '⠈'], ['primary', '⣠⠏'], ['muted', '⠆'], ['primary', '⡟'], ['', ' '], ['muted', '⡠⠂⢿⡀⡘'], ['', ' '], ['muted', '⣥⠘']],
  [['', '      '], ['primary', '⡆'], ['muted', '⢶'], ['', ' '], ['muted', '⢀'], ['', ' '], ['muted', '⡗'], ['', '  '], ['muted', '⡉'], ['', ' '], ['muted', '⡂'], ['', ' '], ['primary', '⠙⠲⣍'], ['label', '⡻'], ['warn', '⠟'], ['muted', '⠁'], ['', '  '], ['muted', '⣈⡤⣖'], ['primary', '⠩⢚⡜'], ['', ' '], ['muted', '⠔⢢'], ['', ' '], ['muted', '⣾⠢'], ['', ' '], ['muted', '⢐⠇']],
  [['', '    '], ['muted', '⢂'], ['', ' '], ['muted', '⠹⡈'], ['primary', '⣃'], ['', ' '], ['muted', '⡐⣷'], ['', '  '], ['muted', '⠙'], ['primary', '⠦⡀'], ['', '   '], ['muted', '⠈'], ['primary', '⠙'], ['muted', '⠾⢕⡀'], ['primary', '⠈'], ['muted', '⢉⣈⡠⣲'], ['primary', '⠋'], ['', ' '], ['muted', '⠤'], ['', ' '], ['muted', '⢐'], ['primary', '⢀'], ['muted', '⢇'], ['primary', '⢃⢠'], ['muted', '⡍']],
  [['', '       '], ['muted', '⠳'], ['primary', '⠈'], ['muted', '⢆'], ['', ' '], ['muted', '⢸'], ['primary', '⡄'], ['', ' '], ['primary', '⠠'], ['', '  '], ['muted', '⠤'], ['', '   '], ['muted', '⠒'], ['', '  '], ['muted', '⠉'], ['', ' '], ['muted', '⠻⠬⣞'], ['primary', '⠁'], ['muted', '⠒'], ['', '  '], ['muted', '⢠⠗⠣'], ['', ' '], ['primary', '⠠⠆']],
  [['', '       '], ['muted', '⢄⠱⡜'], ['primary', '⢂'], ['', ' '], ['muted', '⠹⣢'], ['primary', '⣀'], ['muted', '⡀⠉'], ['', ' '], ['primary', '⠂'], ['muted', '⢁'], ['primary', '⣀'], ['label', '⣤⣌'], ['', ' '], ['muted', '⠤'], ['', '     '], ['muted', '⠭⠍⠉⠤⠖'], ['', ' '], ['muted', '⡁'], ['primary', '⠁'], ['muted', '⠈']],
  [['', '       '], ['muted', '⠂'], ['', ' '], ['muted', '⡈'], ['primary', '⠢'], ['muted', '⡑'], ['primary', '⢔'], ['', ' '], ['muted', '⠛⠚⠩'], ['primary', '⠭'], ['muted', '⣭⣭⡵'], ['label', '⠿'], ['warn', '⣿'], ['label', '⡋'], ['muted', '⠙⠒'], ['', ' '], ['muted', '⠤'], ['', ' '], ['muted', '⣀⡉⠩⠄'], ['', ' '], ['primary', '⢠⠜'], ['muted', '⠁']],
  [['', '         '], ['muted', '⠌⠢⣈'], ['', ' '], ['primary', '⠑'], ['muted', '⠬'], ['primary', '⡀'], ['', '     '], ['muted', '⠘'], ['label', '⣿'], ['', '      '], ['muted', '⡠⠔'], ['', ' '], ['primary', '⢠⠖'], ['muted', '⠁']],
  [['', '           '], ['primary', '⠈⠐⠄'], ['muted', '⣀'], ['', ' '], ['primary', '⠁'], ['muted', '⠤⣤'], ['primary', '⣀⣀⣀'], ['label', '⣿'], ['primary', '⣀'], ['muted', '⣀⠠⠄⢂'], ['primary', '⢁⣠'], ['muted', '⠦'], ['primary', '⠋']],
  [['', '              '], ['muted', '⠈'], ['primary', '⠁'], ['muted', '⢀'], ['', '   '], ['muted', '⠎⡁'], ['label', '⣷'], ['', '   '], ['muted', '⠂'], ['', ' '], ['muted', '⠈']],
  [['', '                    '], ['muted', '⠑⠶'], ['label', '⡏'], ['', ' '], ['muted', '⣀⠄'], ['', ' '], ['muted', '⠌']]
]

const ARMILLARY_ORB_36: RichArt = [
  [['', '              '], ['muted', '⡠⡔⠉⢙⠒⢆⡀']],
  [['', '               '], ['muted', '⣉⢤⣙⡀'], ['', ' '], ['muted', '⠢⠩⢁'], ['primary', '⡒'], ['muted', '⢤⡀']],
  [['', '           '], ['muted', '⡤⠒⠉⠁'], ['', ' '], ['label', '⢹'], ['muted', '⠉'], ['primary', '⢈⣁'], ['muted', '⣀'], ['', '   '], ['muted', '⡁'], ['primary', '⢨'], ['muted', '⡒'], ['primary', '⢄']],
  [['', '       '], ['muted', '⣀⣴⠶⠦⠤⠴'], ['primary', '⢤⡤'], ['muted', '⣜'], ['primary', '⢙⣻'], ['muted', '⠷⠕⠶⠒⠓⠦'], ['', '   '], ['muted', '⢪⠳'], ['primary', '⡀']],
  [['', '      '], ['primary', '⣴⡟'], ['muted', '⠁⠒⠒⠢⣖⠙⢃'], ['', ' '], ['muted', '⣩⡤⢄⡒'], ['primary', '⢶'], ['muted', '⡄'], ['', '      '], ['muted', '⠱⡜⡄']],
  [['', '     '], ['muted', '⡜⢻'], ['primary', '⠄'], ['', '  '], ['muted', '⠠'], ['', '  '], ['muted', '⢀⠔'], ['', ' '], ['label', '⣽'], ['muted', '⠓⠒⠚⠦⣽'], ['', '  '], ['muted', '⠋'], ['', '    '], ['muted', '⠰⠘'], ['primary', '⠄']],
  [['', '    '], ['muted', '⢈⠇⠹⡇'], ['', ' '], ['muted', '⠈'], ['', ' '], ['primary', '⢀'], ['muted', '⡔⠥⠴⠴'], ['label', '⣿'], ['muted', '⣏⡉⠓⠆⡡'], ['', ' '], ['muted', '⢀⠸'], ['', ' '], ['muted', '⡄'], ['', ' '], ['muted', '⠘⠈⢁⠸']],
  [['', '    '], ['muted', '⣸⡂'], ['', ' '], ['primary', '⠻'], ['muted', '⡄'], ['', ' '], ['muted', '⣠⢋⠔'], ['', ' '], ['muted', '⣩⣚'], ['warn', '⣿'], ['label', '⣷⣄'], ['muted', '⡙⠶⡇'], ['', ' '], ['muted', '⢸⢠⠏'], ['', '      '], ['muted', '⣀']],
  [['', ' '], ['muted', '⢐'], ['', '  '], ['muted', '⣃⡞'], ['', '  '], ['muted', '⠛⣰'], ['primary', '⠃'], ['muted', '⣆⢀⣶'], ['label', '⣴⣿'], ['warn', '⣿'], ['label', '⣿⣿'], ['muted', '⣱⣴⠃'], ['', ' '], ['primary', '⡀'], ['muted', '⠰⣤⠃'], ['', '  '], ['muted', '⣈⣉⣀']],
  [['', '  '], ['muted', '⢀⡰⠍⡇⠈'], ['', ' '], ['muted', '⠚⡙⢿⣿'], ['label', '⢻⣿'], ['warn', '⢻⣿⣿⣿'], ['label', '⣿⣿'], ['muted', '⢿'], ['label', '⠛⢻⡟'], ['muted', '⢸'], ['label', '⡟'], ['primary', '⢲'], ['', '  '], ['muted', '⠛']],
  [['', '    '], ['muted', '⡇⡇'], ['', '  '], ['muted', '⡘⢀⠄'], ['primary', '⠙⢦'], ['muted', '⡈⠓'], ['label', '⢫⣿⣯⡿'], ['muted', '⠣'], ['', '  '], ['muted', '⢸'], ['primary', '⠇⡼'], ['muted', '⠁⠈⣧'], ['', '   '], ['muted', '⠅']],
  [['', '    '], ['muted', '⢡⢴'], ['', '  '], ['muted', '⡧'], ['', ' '], ['muted', '⠐'], ['', '  '], ['primary', '⠙⠦'], ['muted', '⣛'], ['warn', '⡿'], ['muted', '⠏'], ['', ' '], ['muted', '⢀⣠'], ['primary', '⡔'], ['muted', '⠳'], ['primary', '⡴⠁'], ['muted', '⠬'], ['', ' '], ['muted', '⣽'], ['', '  '], ['muted', '⠇']],
  [['', '     '], ['muted', '⠆⢧'], ['', ' '], ['muted', '⢻'], ['', '  '], ['muted', '⠳'], ['primary', '⠄'], ['', '  '], ['primary', '⠈'], ['muted', '⢛⠻⣄⢉⡤⢴⠞'], ['', '   '], ['muted', '⣡⠏'], ['', ' '], ['muted', '⠎']],
  [['', '     '], ['primary', '⠈'], ['muted', '⢌⢦⠘⢧'], ['', '  '], ['muted', '⠄'], ['', '   '], ['muted', '⣀'], ['', '  '], ['muted', '⠈⠙⠃⠤⠤'], ['', ' '], ['muted', '⣊'], ['', '  '], ['muted', '⠉']],
  [['', '       '], ['muted', '⠡⡧⡈'], ['primary', '⠙'], ['muted', '⠷⠲⣖⣒⣯'], ['warn', '⢿'], ['label', '⡗'], ['muted', '⠓⠤'], ['', '      '], ['muted', '⡴'], ['primary', '⠁']],
  [['', '        '], ['muted', '⢤⡈⠒⢄⡀'], ['', '   '], ['label', '⢹'], ['muted', '⡇'], ['', '     '], ['muted', '⣀⠴'], ['primary', '⠂']],
  [['', '         '], ['muted', '⠈⠐⠆'], ['', ' '], ['primary', '⠐⠒⡲'], ['label', '⢾'], ['muted', '⠓⠒'], ['', '  '], ['primary', '⠒⠊']],
  [['', '               '], ['muted', '⠠'], ['label', '⣾'], ['', ' '], ['muted', '⣀']]
]

const ARMILLARY_ORB_28: RichArt = [
  [['', '           '], ['muted', '⠰⡌⢙⠐⠤']],
  [['', '         '], ['muted', '⣈⡤⠔⢴⡶⠤⠈'], ['', '  '], ['muted', '⠍⠂⢄']],
  [['', '      '], ['primary', '⣀'], ['muted', '⣤⡌⢡'], ['primary', '⣀⣀'], ['muted', '⠜⢧⡼⠧⠤⠦'], ['', ' '], ['muted', '⠊⠁⠕⢄']],
  [['', '    '], ['muted', '⢠'], ['primary', '⡾⠁'], ['', '  '], ['muted', '⠴⠚'], ['', ' '], ['primary', '⢉'], ['muted', '⡥⠄⠲⣆'], ['', '     '], ['muted', '⠪⢢']],
  [['', '   '], ['muted', '⢠⠋'], ['primary', '⡇'], ['', '  '], ['muted', '⠊⢀'], ['', '  '], ['label', '⢸⡏'], ['muted', '⢁⡙⢺⠃'], ['', ' '], ['muted', '⡱'], ['', '   '], ['muted', '⠆⢃']],
  [['', '   '], ['muted', '⢰'], ['', ' '], ['muted', '⢹⡐'], ['', ' '], ['primary', '⠠'], ['muted', '⢊⠨⠍'], ['label', '⣽⣗'], ['muted', '⠂⢌⡸'], ['', ' '], ['muted', '⡢⣠⠃'], ['', '   '], ['muted', '⠈']],
  [['', '   '], ['muted', '⣏⠆'], ['', ' '], ['muted', '⠓⣰'], ['primary', '⢡'], ['', ' '], ['muted', '⣦'], ['label', '⣹'], ['warn', '⣿'], ['label', '⣿⣟'], ['muted', '⣆⡆'], ['', ' '], ['muted', '⡀⢯⠇'], ['', '  '], ['muted', '⣒⣀']],
  [['', '   '], ['muted', '⣏'], ['', ' '], ['muted', '⠁⢊'], ['label', '⠙⢿'], ['muted', '⡹'], ['label', '⢿'], ['warn', '⣻⣿⣿'], ['label', '⣿⠿'], ['muted', '⠟'], ['label', '⢻'], ['muted', '⡇⡿'], ['primary', '⢱'], ['muted', '⡀'], ['', ' '], ['muted', '⠁']],
  [['', '   '], ['muted', '⠋'], ['', '  '], ['muted', '⣤⠐'], ['', ' '], ['primary', '⠑'], ['muted', '⢦⡉'], ['label', '⣾⡿'], ['muted', '⠋'], ['', ' '], ['muted', '⢀'], ['primary', '⡜'], ['muted', '⡰⠃'], ['', ' '], ['muted', '⣇'], ['', ' '], ['muted', '⣠']],
  [['', '   '], ['muted', '⠘⢡'], ['', ' '], ['muted', '⢾'], ['', ' '], ['muted', '⠠⡄'], ['', ' '], ['muted', '⠉⠻⣵⡀⢒⣉⡜'], ['primary', '⠁'], ['', '  '], ['muted', '⠟⢠']],
  [['', '    '], ['muted', '⠘⡤⡘'], ['primary', '⢆'], ['', '    '], ['label', '⣀'], ['muted', '⡀'], ['', ' '], ['muted', '⠉⠃⠤⠤⢔⠉'], ['', ' '], ['muted', '⠃']],
  [['', '      '], ['muted', '⠻⢄⠙⠑⠓⠝'], ['label', '⢻⡏'], ['', '     '], ['primary', '⡀'], ['muted', '⠞⠁']],
  [['', '       '], ['muted', '⠢⢉⠂⠤⢀⣼'], ['label', '⡧'], ['', '  '], ['muted', '⢀⠤⠊⠁']],
  [['', '            '], ['muted', '⢼⡇⣀']]
]

const LOGO_GRADIENT = [0, 0, 1, 1, 2, 2] as const

const colorize = (art: string[], gradient: readonly number[], c: ThemeColors): Line[] => {
  const p = [c.primary, c.accent, c.border, c.muted]

  return art.map((text, i) => [[p[gradient[i]!] ?? c.muted, text]])
}

const richArtWidth = (art: RichArt) =>
  art.reduce((m, line) => Math.max(m, line.reduce((sum, [, text]) => sum + text.length, 0)), 0)

export const LOGO_WIDTH = Math.max(...LOGO_ART.map(line => line.length))
export const HERO_WIDTH = richArtWidth(ARMILLARY_ORB_64)

export const logo = (c: ThemeColors): Line[] => colorize(LOGO_ART, LOGO_GRADIENT, c)

export const hero = (c: ThemeColors, maxWidth = Infinity): Line[] => {
  if (maxWidth >= 64) {
    return fromRoles(ARMILLARY_ORB_64, c)
  }

  if (maxWidth >= 48) {
    return fromRoles(ARMILLARY_ORB_48, c)
  }

  if (maxWidth >= 36) {
    return fromRoles(ARMILLARY_ORB_36, c)
  }

  return fromRoles(ARMILLARY_ORB_28, c)
}

const fromRoles = (art: RichArt, c: Pick<ThemeColors, ColorRole>): Line[] =>
  art.map(line => line.map(([role, text]) => [role ? c[role] : '', text]))

export const artWidth = (lines: Line[]) =>
  lines.reduce((m, line) => Math.max(m, line.reduce((sum, [, text]) => sum + text.length, 0)), 0)

type ColorRole = 'accent' | 'label' | 'muted' | 'primary' | 'warn'
type RichArt = readonly (readonly (readonly [ColorRole | '', string])[])[]
export type Line = [string, string][]
