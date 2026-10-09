# T-557 / T-596 appendix: every variant, layer, family and period (generated)

Generated 9 Oct 2026 by `python -m replay_lab.tools.target_exit_study evaluate` (code `d29e879` snapshot + the study tool). REPLAY data, not live recommendations. Method, split and caveats: `T-557-exit-study.md`. "underlying (X set)" = the underlying-only result on the ideas of layer X (R of the underlying risk, cost proxy); "X premium" = net of `config/costs.yaml`. `*_PRE_2024-11-20` = index sessions before the SEBI one-weekly-expiry rule.

### REAL_OPTION premium - all ideas - development

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 re-price at activation | 267 | 30 | 0 | 0.71 | 42.7 % [37-49] | 16.5 % | 15.7 % | 37.1 % | 405 | -2 [-906 to 971] | +0.047 | -632 | -100,102 |
| A2 re-price at activation + theta | 267 | 30 | 0 | 0.70 | 43.1 % [37-49] | 16.5 % | 15.7 % | 37.1 % | 404 | -3 [-902 to 966] | +0.047 | -849 | -99,512 |
| B0 baseline (live rules) | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 37.5 % | 457 | 49 [-864 to 1,035] | +0.055 | 13,143 | -95,007 |
| B1 A1 + sqrt(time left) | 261 | 29 | 6 | 0.53 | 54.0 % [48-60] | 16.1 % | 21.8 % | 39.1 % | 352 | 8 [-842 to 873] | +0.044 | 2,186 | -88,770 |
| B2 A2 + sqrt(time left) | 261 | 29 | 6 | 0.52 | 54.0 % [48-60] | 16.1 % | 21.8 % | 39.1 % | 349 | 5 [-842 to 868] | +0.043 | 1,388 | -88,770 |
| C1 skip if T1 < 1.3R | 0 | 0 | 267 | - | - | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | 267 | 30 | 0 | 1.30 | 26.2 % [21-32] | 20.2 % | 4.9 % | 39.0 % | 493 | 85 [-869 to 1,117] | +0.086 | 22,712 | -94,599 |
| D1 stop to cost at T1, no trailing | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 39.3 % | 482 | 74 [-844 to 1,080] | +0.067 | 19,800 | -92,982 |
| D2 hold for T3, static stop | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 41.2 % | 312 | -95 [-1,034 to 909] | +0.016 | -25,382 | -108,486 |
| D3 exit all at T1, static stop | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 50.9 % | 134 | -272 [-696 to 193] | -0.060 | -72,602 | -90,736 |
| D4 book half at T1, rest live | 267 | 30 | 0 | 0.70 | 43.4 % [38-49] | 16.5 % | 16.1 % | 47.2 % | 305 | -97 [-760 to 633] | +0.001 | -25,859 | -81,930 |
| E1 no activation after 14:45 | 246 | 30 | 21 | 0.70 | 47.2 % [41-53] | 17.9 % | 17.5 % | 39.0 % | 514 | 128 [-834 to 1,216] | +0.087 | 31,481 | -92,347 |
| E2 no activation after 12:30 | 166 | 26 | 101 | 0.70 | 51.8 % [44-59] | 21.7 % | 21.7 % | 38.6 % | 513 | 128 [-1,143 to 1,626] | +0.128 | 21,218 | -61,456 |
| X1 A2 + C2 | 267 | 30 | 0 | 1.30 | 24.7 % [20-30] | 19.9 % | 4.1 % | 38.6 % | 411 | 4 [-925 to 1,001] | +0.065 | 942 | -99,183 |
| X2 A2 + C2 + D4 | 267 | 30 | 0 | 1.30 | 24.7 % [20-30] | 19.9 % | 4.1 % | 40.8 % | 307 | -98 [-940 to 803] | +0.024 | -26,191 | -98,869 |
| X3 A2 + C2 + D3 | 267 | 30 | 0 | 1.30 | 24.7 % [20-30] | 19.9 % | 4.1 % | 42.7 % | 118 | -288 [-1,073 to 599] | -0.038 | -76,863 | -113,994 |
| X4 A2 + C2 + D4 + E1 | 246 | 30 | 21 | 1.30 | 26.8 % [22-33] | 21.5 % | 4.5 % | 42.7 % | 351 | -32 [-918 to 963] | +0.053 | -7,853 | -93,248 |
| X5 A2 + D4 | 267 | 30 | 0 | 0.70 | 43.1 % [37-49] | 16.5 % | 15.7 % | 46.8 % | 265 | -137 [-796 to 585] | -0.004 | -36,538 | -88,218 |
| X6 A2 + C2 + D3 + E1 | 246 | 30 | 21 | 1.30 | 26.8 % [22-33] | 21.5 % | 4.5 % | 44.7 % | 146 | -238 [-1,088 to 715] | -0.014 | -58,525 | -106,720 |

### REAL_OPTION premium - all ideas - held_out

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 re-price at activation | 409 | 5 | 0 | 0.72 | 56.0 % [51-61] | 14.2 % | 18.3 % | 50.6 % | 1,152 | 811 [-705 to 2,010] | +0.252 | 331,727 | -74,215 |
| A2 re-price at activation + theta | 409 | 5 | 0 | 0.71 | 56.7 % [52-61] | 13.9 % | 18.3 % | 50.6 % | 1,127 | 787 [-762 to 1,988] | +0.246 | 321,900 | -81,011 |
| B0 baseline (live rules) | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 49.9 % | 1,088 | 748 [-725 to 1,865] | +0.248 | 305,994 | -78,520 |
| B1 A1 + sqrt(time left) | 409 | 5 | 0 | 0.58 | 68.0 % [63-72] | 13.9 % | 24.9 % | 48.7 % | 1,040 | 700 [-663 to 1,825] | +0.227 | 286,351 | -74,363 |
| B2 A2 + sqrt(time left) | 409 | 5 | 0 | 0.57 | 68.0 % [63-72] | 13.9 % | 24.9 % | 48.7 % | 1,025 | 685 [-662 to 1,800] | +0.223 | 280,272 | -73,464 |
| C1 skip if T1 < 1.3R | 0 | 0 | 409 | - | - | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | 409 | 5 | 0 | 1.30 | 32.8 % [28-38] | 16.1 % | 2.7 % | 53.1 % | 1,235 | 894 [-673 to 2,031] | +0.305 | 365,737 | -73,024 |
| D1 stop to cost at T1, no trailing | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 52.1 % | 1,243 | 902 [-582 to 2,162] | +0.299 | 368,848 | -68,417 |
| D2 hold for T3, static stop | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 59.2 % | 1,425 | 1,082 [-715 to 2,524] | +0.359 | 442,732 | -73,579 |
| D3 exit all at T1, static stop | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 66.0 % | 746 | 408 [-355 to 973] | +0.132 | 167,066 | -52,927 |
| D4 book half at T1, rest live | 409 | 5 | 0 | 0.71 | 57.2 % [52-62] | 13.9 % | 19.1 % | 61.1 % | 872 | 540 [-579 to 1,352] | +0.179 | 220,742 | -67,664 |
| E1 no activation after 14:45 | 401 | 5 | 8 | 0.71 | 58.4 % [54-63] | 14.2 % | 19.5 % | 49.6 % | 1,101 | 760 [-751 to 1,869] | +0.252 | 304,575 | -78,316 |
| E2 no activation after 12:30 | 309 | 5 | 100 | 0.71 | 65.0 % [60-70] | 16.5 % | 24.9 % | 50.8 % | 1,251 | 901 [-802 to 2,133] | +0.325 | 278,502 | -66,305 |
| X1 A2 + C2 | 409 | 5 | 0 | 1.30 | 31.8 % [28-36] | 16.1 % | 2.2 % | 52.8 % | 1,271 | 930 [-729 to 2,154] | +0.296 | 380,179 | -77,403 |
| X2 A2 + C2 + D4 | 409 | 5 | 0 | 1.30 | 31.8 % [28-36] | 16.1 % | 2.2 % | 54.8 % | 1,131 | 794 [-672 to 1,869] | +0.250 | 324,670 | -77,412 |
| X3 A2 + C2 + D3 | 409 | 5 | 0 | 1.30 | 31.8 % [28-36] | 16.1 % | 2.2 % | 60.1 % | 1,069 | 729 [-668 to 1,802] | +0.233 | 297,971 | -85,145 |
| X4 A2 + C2 + D4 + E1 | 401 | 5 | 8 | 1.30 | 32.4 % [28-37] | 16.5 % | 2.2 % | 54.6 % | 1,145 | 806 [-696 to 1,873] | +0.254 | 323,251 | -77,208 |
| X5 A2 + D4 | 409 | 5 | 0 | 0.71 | 56.7 % [52-61] | 13.9 % | 18.3 % | 61.6 % | 905 | 573 [-600 to 1,435] | +0.177 | 234,169 | -70,386 |
| X6 A2 + C2 + D3 + E1 | 401 | 5 | 8 | 1.30 | 32.4 % [28-37] | 16.5 % | 2.2 % | 60.1 % | 1,082 | 740 [-692 to 1,806] | +0.237 | 296,552 | -84,941 |

### MODELLED premium - all ideas - development

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 re-price at activation | 41105 | 378 | 5 | 0.72 | 40.3 % [40-41] | 18.9 % | 8.3 % | 37.4 % | 293 | -47 [-144 to 54] | -0.014 | -1,913,346 | -3,385,029 |
| A2 re-price at activation + theta | 41076 | 378 | 34 | 0.71 | 40.9 % [40-41] | 18.8 % | 8.4 % | 37.3 % | 291 | -49 [-147 to 50] | -0.015 | -2,011,965 | -3,472,393 |
| B0 baseline (live rules) | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 37.2 % | 288 | -52 [-146 to 44] | -0.016 | -2,117,861 | -3,504,581 |
| B1 A1 + sqrt(time left) | 40602 | 377 | 508 | 0.59 | 52.1 % [52-53] | 18.1 % | 13.8 % | 37.3 % | 281 | -52 [-149 to 43] | -0.016 | -2,121,608 | -3,391,418 |
| B2 A2 + sqrt(time left) | 40563 | 377 | 547 | 0.58 | 52.8 % [52-53] | 18.0 % | 14.0 % | 37.3 % | 281 | -52 [-148 to 42] | -0.016 | -2,095,638 | -3,416,736 |
| C1 skip if T1 < 1.3R | 0 | 0 | 41110 | - | - | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | 41110 | 378 | 0 | 1.30 | 21.2 % [21-22] | 22.1 % | 2.0 % | 38.5 % | 300 | -40 [-141 to 67] | -0.012 | -1,636,301 | -3,508,815 |
| D1 stop to cost at T1, no trailing | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 38.2 % | 292 | -48 [-149 to 59] | -0.013 | -1,968,207 | -3,491,125 |
| D2 hold for T3, static stop | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 42.2 % | 310 | -30 [-150 to 96] | -0.007 | -1,222,025 | -3,273,754 |
| D3 exit all at T1, static stop | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 51.3 % | 203 | -136 [-209 to -59] | -0.042 | -5,609,596 | -5,996,792 |
| D4 book half at T1, rest live | 41110 | 378 | 0 | 0.72 | 41.3 % [41-42] | 19.6 % | 8.9 % | 48.1 % | 245 | -90 [-171 to -7] | -0.027 | -3,693,623 | -4,373,949 |
| E1 no activation after 14:45 | 38351 | 377 | 2759 | 0.72 | 43.9 % [43-44] | 20.9 % | 9.5 % | 38.2 % | 302 | -36 [-135 to 65] | -0.010 | -1,381,491 | -2,908,065 |
| E2 no activation after 12:30 | 29042 | 376 | 12068 | 0.72 | 49.0 % [48-50] | 24.7 % | 11.5 % | 38.1 % | 343 | 12 [-111 to 135] | +0.004 | 354,539 | -1,511,683 |
| X1 A2 + C2 | 41076 | 378 | 34 | 1.30 | 20.4 % [20-21] | 21.3 % | 1.8 % | 38.8 % | 304 | -36 [-140 to 74] | -0.011 | -1,476,442 | -3,487,727 |
| X2 A2 + C2 + D4 | 41076 | 378 | 34 | 1.30 | 20.4 % [20-21] | 21.3 % | 1.8 % | 41.0 % | 284 | -54 [-151 to 48] | -0.016 | -2,213,609 | -3,803,757 |
| X3 A2 + C2 + D3 | 41076 | 378 | 34 | 1.30 | 20.4 % [20-21] | 21.3 % | 1.8 % | 44.2 % | 268 | -71 [-175 to 36] | -0.020 | -2,930,346 | -4,104,761 |
| X4 A2 + C2 + D4 + E1 | 38319 | 377 | 2791 | 1.30 | 21.7 % [21-22] | 22.7 % | 1.9 % | 42.3 % | 297 | -39 [-143 to 66] | -0.011 | -1,479,598 | -3,192,628 |
| X5 A2 + D4 | 41076 | 378 | 34 | 0.71 | 40.9 % [40-41] | 18.8 % | 8.4 % | 48.3 % | 248 | -87 [-170 to -0] | -0.027 | -3,572,805 | -4,325,018 |
| X6 A2 + C2 + D3 + E1 | 38319 | 377 | 2791 | 1.30 | 21.7 % [21-22] | 22.7 % | 1.9 % | 45.8 % | 280 | -58 [-167 to 52] | -0.016 | -2,214,259 | -3,492,699 |

### MODELLED premium - all ideas - held_out

| Variant | n | Sessions | Skipped | Median T1 (R) | T1 before stop [95 %] | Stop first | Final target | Net win rate | Gross Rs/lot | Net Rs/lot [session 95 %] | Net R | Total net Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 re-price at activation | 12775 | 121 | 1 | 0.72 | 37.4 % [37-38] | 18.2 % | 7.5 % | 37.4 % | 226 | -128 [-297 to 38] | -0.035 | -1,632,308 | -2,250,030 |
| A2 re-price at activation + theta | 12768 | 121 | 8 | 0.71 | 38.0 % [37-39] | 18.1 % | 7.6 % | 37.5 % | 225 | -129 [-297 to 35] | -0.035 | -1,641,143 | -2,245,133 |
| B0 baseline (live rules) | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 37.2 % | 220 | -134 [-296 to 26] | -0.036 | -1,708,922 | -2,309,313 |
| B1 A1 + sqrt(time left) | 12608 | 121 | 168 | 0.58 | 49.1 % [48-50] | 17.8 % | 13.3 % | 37.1 % | 179 | -169 [-319 to -10] | -0.045 | -2,130,166 | -2,644,931 |
| B2 A2 + sqrt(time left) | 12597 | 121 | 179 | 0.57 | 49.9 % [49-51] | 17.7 % | 13.5 % | 37.1 % | 180 | -169 [-319 to -11] | -0.045 | -2,123,637 | -2,638,921 |
| C1 skip if T1 < 1.3R | 1 | 1 | 12775 | 1.43 | 0.0 % [0-79] | 0.0 % | 0.0 % | 0.0 % | -125 | -199 [n/a] | -0.284 | -199 | -199 |
| C2 raise T1 to 1.3R | 12776 | 121 | 0 | 1.30 | 18.5 % [18-19] | 20.9 % | 1.7 % | 38.1 % | 240 | -114 [-296 to 67] | -0.032 | -1,457,076 | -2,224,143 |
| D1 stop to cost at T1, no trailing | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 38.3 % | 231 | -123 [-291 to 43] | -0.033 | -1,566,526 | -2,214,283 |
| D2 hold for T3, static stop | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 41.5 % | 230 | -124 [-311 to 62] | -0.032 | -1,582,801 | -2,452,304 |
| D3 exit all at T1, static stop | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 49.4 % | 129 | -225 [-336 to -116] | -0.065 | -2,871,223 | -3,096,495 |
| D4 book half at T1, rest live | 12776 | 121 | 0 | 0.72 | 38.4 % [38-39] | 18.8 % | 8.0 % | 46.7 % | 173 | -176 [-308 to -47] | -0.049 | -2,253,567 | -2,666,569 |
| E1 no activation after 14:45 | 11882 | 121 | 894 | 0.72 | 40.9 % [40-42] | 20.2 % | 8.5 % | 38.2 % | 229 | -124 [-293 to 48] | -0.033 | -1,476,581 | -2,081,289 |
| E2 no activation after 12:30 | 8886 | 121 | 3890 | 0.72 | 44.5 % [44-46] | 24.5 % | 9.8 % | 37.0 % | 167 | -180 [-358 to 13] | -0.045 | -1,601,819 | -2,243,523 |
| X1 A2 + C2 | 12768 | 121 | 8 | 1.30 | 17.9 % [17-19] | 20.0 % | 1.5 % | 38.3 % | 234 | -120 [-306 to 62] | -0.034 | -1,534,277 | -2,326,882 |
| X2 A2 + C2 + D4 | 12768 | 121 | 8 | 1.30 | 17.9 % [17-19] | 20.0 % | 1.5 % | 40.2 % | 209 | -143 [-307 to 20] | -0.040 | -1,825,240 | -2,468,167 |
| X3 A2 + C2 + D3 | 12768 | 121 | 8 | 1.30 | 17.9 % [17-19] | 20.0 % | 1.5 % | 43.1 % | 188 | -165 [-327 to -9] | -0.046 | -2,111,166 | -2,742,863 |
| X4 A2 + C2 + D4 + E1 | 11875 | 121 | 901 | 1.30 | 19.1 % [18-20] | 21.4 % | 1.6 % | 41.5 % | 217 | -134 [-306 to 41] | -0.038 | -1,595,954 | -2,250,279 |
| X5 A2 + D4 | 12768 | 121 | 8 | 0.71 | 38.0 % [37-39] | 18.1 % | 7.6 % | 46.9 % | 176 | -173 [-309 to -40] | -0.048 | -2,211,109 | -2,624,883 |
| X6 A2 + C2 + D3 + E1 | 11875 | 121 | 901 | 1.30 | 19.1 % [18-20] | 21.4 % | 1.6 % | 44.6 % | 196 | -158 [-329 to 15] | -0.043 | -1,872,061 | -2,521,399 |

### D-19 three measures - ALL - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 263 | 58.6 % [52-64] | 14.8 % | 74.0 % | no / no | 60.8 % | no / no | -0.102 [-0.265 to +0.066] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 267 | 43.4 % [38-49] | 16.5 % | - | - | - | - | +0.055 | 49 [-864 to 1,035] |
| B0 baseline (live rules) | underlying (MODELLED set) | 40071 | 57.4 % [57-58] | 12.4 % | 74.0 % | no / no | 58.9 % | no / no | -0.076 [-0.095 to -0.058] | - |
| B0 baseline (live rules) | MODELLED premium | 41110 | 41.3 % [41-42] | 19.6 % | - | - | - | - | -0.016 | -52 [-146 to 44] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 263 | 58.6 % [52-64] | 14.8 % | 74.0 % | no / no | 60.8 % | no / no | -0.097 [-0.256 to +0.062] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 267 | 43.4 % [38-49] | 16.5 % | - | - | - | - | +0.067 | 74 [-844 to 1,080] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 40071 | 57.4 % [57-58] | 12.4 % | 74.0 % | no / no | 58.9 % | no / no | -0.077 [-0.097 to -0.059] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 41110 | 41.3 % [41-42] | 19.6 % | - | - | - | - | -0.013 | -48 [-149 to 59] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 263 | 58.6 % [52-64] | 14.8 % | 74.0 % | no / no | 60.8 % | no / no | -0.158 [-0.334 to +0.019] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 267 | 43.4 % [38-49] | 16.5 % | - | - | - | - | +0.016 | -95 [-1,034 to 909] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 40071 | 57.4 % [57-58] | 12.4 % | 74.0 % | no / no | 58.9 % | no / no | -0.078 [-0.104 to -0.053] | - |
| D2 hold for T3, static stop | MODELLED premium | 41110 | 41.3 % [41-42] | 19.6 % | - | - | - | - | -0.007 | -30 [-150 to 96] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 263 | 58.6 % [52-64] | 14.8 % | 74.0 % | no / no | 60.8 % | no / no | -0.122 [-0.215 to -0.033] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 267 | 43.4 % [38-49] | 16.5 % | - | - | - | - | -0.060 | -272 [-696 to 193] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 40071 | 57.4 % [57-58] | 12.4 % | 74.0 % | no / no | 58.9 % | no / no | -0.096 [-0.110 to -0.084] | - |
| D3 exit all at T1, static stop | MODELLED premium | 41110 | 41.3 % [41-42] | 19.6 % | - | - | - | - | -0.042 | -136 [-209 to -59] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 263 | 58.6 % [52-64] | 14.8 % | 74.0 % | no / no | 60.8 % | no / no | -0.121 [-0.249 to +0.013] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 267 | 43.4 % [38-49] | 16.5 % | - | - | - | - | +0.001 | -97 [-760 to 633] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 40071 | 57.4 % [57-58] | 12.4 % | 74.0 % | no / no | 58.9 % | no / no | -0.088 [-0.104 to -0.074] | - |
| D4 book half at T1, rest live | MODELLED premium | 41110 | 41.3 % [41-42] | 19.6 % | - | - | - | - | -0.027 | -90 [-171 to -7] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 263 | 41.1 % [35-47] | 21.3 % | 61.1 % | no / no | 43.1 % | no / no | -0.119 [-0.327 to +0.098] | - |
| A1 re-price at activation | REAL_OPTION premium | 267 | 42.7 % [37-49] | 16.5 % | - | - | - | - | +0.047 | -2 [-906 to 971] |
| A1 re-price at activation | underlying (MODELLED set) | 40074 | 40.8 % [40-41] | 19.6 % | 61.1 % | no / no | 42.2 % | no / no | -0.087 [-0.113 to -0.063] | - |
| A1 re-price at activation | MODELLED premium | 41105 | 40.3 % [40-41] | 18.9 % | - | - | - | - | -0.014 | -47 [-144 to 54] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 263 | 41.1 % [35-47] | 21.3 % | 61.1 % | no / no | 43.1 % | no / no | -0.119 [-0.327 to +0.098] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 267 | 43.1 % [37-49] | 16.5 % | - | - | - | - | +0.047 | -3 [-902 to 966] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 40074 | 40.8 % [40-41] | 19.6 % | 61.1 % | no / no | 42.2 % | no / no | -0.087 [-0.113 to -0.063] | - |
| A2 re-price at activation + theta | MODELLED premium | 41076 | 40.9 % [40-41] | 18.8 % | - | - | - | - | -0.015 | -49 [-147 to 50] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 263 | 55.9 % [50-62] | 19.8 % | 68.7 % | no / no | 56.7 % | no / no | -0.113 [-0.313 to +0.102] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 261 | 54.0 % [48-60] | 16.1 % | - | - | - | - | +0.044 | 8 [-842 to 873] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 40074 | 52.3 % [52-53] | 18.5 % | 67.6 % | no / no | 53.9 % | no / no | -0.089 [-0.114 to -0.067] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 40602 | 52.1 % [52-53] | 18.1 % | - | - | - | - | -0.016 | -52 [-149 to 43] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 263 | 55.9 % [50-62] | 19.8 % | 68.7 % | no / no | 56.7 % | no / no | -0.113 [-0.313 to +0.102] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 261 | 54.0 % [48-60] | 16.1 % | - | - | - | - | +0.043 | 5 [-842 to 868] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 40074 | 52.3 % [52-53] | 18.5 % | 67.6 % | no / no | 53.9 % | no / no | -0.089 [-0.114 to -0.067] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 40563 | 52.8 % [52-53] | 18.0 % | - | - | - | - | -0.016 | -52 [-148 to 42] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 41 | 31.7 % [20-47] | 61.0 % | 36.5 % | no / no | 32.8 % | no / no | -0.427 [-0.683 to -0.156] | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 263 | 20.5 % [16-26] | 20.2 % | 47.3 % | no / no | 18.1 % | yes / no | -0.152 [-0.299 to -0.001] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 267 | 26.2 % [21-32] | 20.2 % | - | - | - | - | +0.086 | 85 [-869 to 1,117] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 40071 | 12.9 % [13-13] | 16.2 % | 44.6 % | no / no | 12.9 % | yes / no | -0.075 [-0.100 to -0.050] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 41110 | 21.2 % [21-22] | 22.1 % | - | - | - | - | -0.012 | -40 [-141 to 67] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 246 | 61.8 % [56-68] | 15.4 % | 74.5 % | no / no | 63.3 % | no / no | -0.094 [-0.261 to +0.083] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 246 | 47.2 % [41-53] | 17.9 % | - | - | - | - | +0.087 | 128 [-834 to 1,216] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 38348 | 59.2 % [59-60] | 12.9 % | 74.3 % | no / no | 60.9 % | no / no | -0.075 [-0.095 to -0.055] | - |
| E1 no activation after 14:45 | MODELLED premium | 38351 | 43.9 % [43-44] | 20.9 % | - | - | - | - | -0.010 | -36 [-135 to 65] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 166 | 61.4 % [54-68] | 21.1 % | 73.5 % | no / no | 65.9 % | no / no | -0.110 [-0.336 to +0.137] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 166 | 51.8 % [44-59] | 21.7 % | - | - | - | - | +0.128 | 128 [-1,143 to 1,626] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 29041 | 63.7 % [63-64] | 15.4 % | 74.3 % | no / no | 65.3 % | no / no | -0.072 [-0.096 to -0.048] | - |
| E2 no activation after 12:30 | MODELLED premium | 29042 | 49.0 % [48-50] | 24.7 % | - | - | - | - | +0.004 | 12 [-111 to 135] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 263 | 19.0 % [15-24] | 26.2 % | 43.5 % | no / no | 16.0 % | yes / no | -0.167 [-0.334 to +0.007] | - |
| X1 A2 + C2 | REAL_OPTION premium | 267 | 24.7 % [20-30] | 19.9 % | - | - | - | - | +0.065 | 4 [-925 to 1,001] |
| X1 A2 + C2 | underlying (MODELLED set) | 40074 | 15.6 % [15-16] | 22.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.088 [-0.116 to -0.061] | - |
| X1 A2 + C2 | MODELLED premium | 41076 | 20.4 % [20-21] | 21.3 % | - | - | - | - | -0.011 | -36 [-140 to 74] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 263 | 19.0 % [15-24] | 26.2 % | 43.5 % | no / no | 16.0 % | yes / no | -0.153 [-0.337 to +0.039] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 267 | 24.7 % [20-30] | 19.9 % | - | - | - | - | +0.024 | -98 [-940 to 803] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 40074 | 15.6 % [15-16] | 22.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.089 [-0.116 to -0.063] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 41076 | 20.4 % [20-21] | 21.3 % | - | - | - | - | -0.016 | -54 [-151 to 48] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 263 | 19.0 % [15-24] | 26.2 % | 43.5 % | no / no | 16.0 % | yes / no | -0.166 [-0.371 to +0.045] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 267 | 24.7 % [20-30] | 19.9 % | - | - | - | - | -0.038 | -288 [-1,073 to 599] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 40074 | 15.6 % [15-16] | 22.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.092 [-0.120 to -0.065] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 41076 | 20.4 % [20-21] | 21.3 % | - | - | - | - | -0.020 | -71 [-175 to 36] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 246 | 20.3 % [16-26] | 27.6 % | 43.5 % | no / no | 17.0 % | yes / no | -0.143 [-0.332 to +0.059] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 246 | 26.8 % [22-33] | 21.5 % | - | - | - | - | +0.053 | -32 [-918 to 963] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 38351 | 16.2 % [16-17] | 23.0 % | 43.5 % | no / no | 16.4 % | no / no | -0.088 [-0.116 to -0.061] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 38319 | 21.7 % [21-22] | 22.7 % | - | - | - | - | -0.011 | -39 [-143 to 66] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 263 | 41.1 % [35-47] | 21.3 % | 61.1 % | no / no | 43.1 % | no / no | -0.138 [-0.313 to +0.049] | - |
| X5 A2 + D4 | REAL_OPTION premium | 267 | 43.1 % [37-49] | 16.5 % | - | - | - | - | -0.004 | -137 [-796 to 585] |
| X5 A2 + D4 | underlying (MODELLED set) | 40074 | 40.8 % [40-41] | 19.6 % | 61.1 % | no / no | 42.2 % | no / no | -0.097 [-0.119 to -0.076] | - |
| X5 A2 + D4 | MODELLED premium | 41076 | 40.9 % [40-41] | 18.8 % | - | - | - | - | -0.027 | -87 [-170 to -0] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 246 | 20.3 % [16-26] | 27.6 % | 43.5 % | no / no | 17.0 % | yes / no | -0.157 [-0.377 to +0.058] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 246 | 26.8 % [22-33] | 21.5 % | - | - | - | - | -0.014 | -238 [-1,088 to 715] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 38351 | 16.2 % [16-17] | 23.0 % | 43.5 % | no / no | 16.4 % | no / no | -0.092 [-0.122 to -0.063] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 38319 | 21.7 % [21-22] | 22.7 % | - | - | - | - | -0.016 | -58 [-167 to 52] |

### D-19 three measures - ALL - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 408 | 68.1 % [64-72] | 10.8 % | 74.8 % | no / no | 63.3 % | yes / yes | +0.076 [-0.220 to +0.247] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 409 | 57.2 % [52-62] | 13.9 % | - | - | - | - | +0.248 | 748 [-725 to 1,865] |
| B0 baseline (live rules) | underlying (MODELLED set) | 12498 | 53.4 % [52-54] | 12.3 % | 73.2 % | no / no | 56.4 % | no / no | -0.089 [-0.119 to -0.057] | - |
| B0 baseline (live rules) | MODELLED premium | 12776 | 38.4 % [38-39] | 18.8 % | - | - | - | - | -0.036 | -134 [-296 to 26] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 408 | 68.1 % [64-72] | 10.8 % | 74.8 % | no / no | 63.3 % | yes / yes | +0.074 [-0.222 to +0.245] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 409 | 57.2 % [52-62] | 13.9 % | - | - | - | - | +0.299 | 902 [-582 to 2,162] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 12498 | 53.4 % [52-54] | 12.3 % | 73.2 % | no / no | 56.4 % | no / no | -0.088 [-0.118 to -0.056] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 12776 | 38.4 % [38-39] | 18.8 % | - | - | - | - | -0.033 | -123 [-291 to 43] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 408 | 68.1 % [64-72] | 10.8 % | 74.8 % | no / no | 63.3 % | yes / yes | +0.162 [-0.182 to +0.391] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 409 | 57.2 % [52-62] | 13.9 % | - | - | - | - | +0.359 | 1,082 [-715 to 2,524] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 12498 | 53.4 % [52-54] | 12.3 % | 73.2 % | no / no | 56.4 % | no / no | -0.093 [-0.133 to -0.053] | - |
| D2 hold for T3, static stop | MODELLED premium | 12776 | 38.4 % [38-39] | 18.8 % | - | - | - | - | -0.032 | -124 [-311 to 62] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 408 | 68.1 % [64-72] | 10.8 % | 74.8 % | no / no | 63.3 % | yes / yes | -0.030 [-0.206 to +0.068] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 409 | 57.2 % [52-62] | 13.9 % | - | - | - | - | +0.132 | 408 [-355 to 973] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 12498 | 53.4 % [52-54] | 12.3 % | 73.2 % | no / no | 56.4 % | no / no | -0.110 [-0.130 to -0.090] | - |
| D3 exit all at T1, static stop | MODELLED premium | 12776 | 38.4 % [38-39] | 18.8 % | - | - | - | - | -0.065 | -225 [-336 to -116] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 408 | 68.1 % [64-72] | 10.8 % | 74.8 % | no / no | 63.3 % | yes / yes | +0.019 [-0.213 to +0.153] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 409 | 57.2 % [52-62] | 13.9 % | - | - | - | - | +0.179 | 540 [-579 to 1,352] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 12498 | 53.4 % [52-54] | 12.3 % | 73.2 % | no / no | 56.4 % | no / no | -0.102 [-0.127 to -0.077] | - |
| D4 book half at T1, rest live | MODELLED premium | 12776 | 38.4 % [38-39] | 18.8 % | - | - | - | - | -0.049 | -176 [-308 to -47] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 408 | 53.9 % [49-59] | 14.0 % | 61.1 % | no / no | 45.3 % | yes / yes | +0.176 [-0.223 to +0.441] | - |
| A1 re-price at activation | REAL_OPTION premium | 409 | 56.0 % [51-61] | 14.2 % | - | - | - | - | +0.252 | 811 [-705 to 2,010] |
| A1 re-price at activation | underlying (MODELLED set) | 12499 | 37.8 % [37-39] | 18.6 % | 61.1 % | no / no | 40.4 % | no / no | -0.100 [-0.143 to -0.056] | - |
| A1 re-price at activation | MODELLED premium | 12775 | 37.4 % [37-38] | 18.2 % | - | - | - | - | -0.035 | -128 [-297 to 38] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 408 | 53.9 % [49-59] | 14.0 % | 61.1 % | no / no | 45.3 % | yes / yes | +0.176 [-0.223 to +0.441] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 409 | 56.7 % [52-61] | 13.9 % | - | - | - | - | +0.246 | 787 [-762 to 1,988] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 12499 | 37.8 % [37-39] | 18.6 % | 61.1 % | no / no | 40.4 % | no / no | -0.100 [-0.143 to -0.056] | - |
| A2 re-price at activation + theta | MODELLED premium | 12768 | 38.0 % [37-39] | 18.1 % | - | - | - | - | -0.035 | -129 [-297 to 35] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 408 | 65.7 % [61-70] | 14.0 % | 66.9 % | no / no | 55.8 % | yes / yes | +0.129 [-0.247 to +0.378] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 409 | 68.0 % [63-72] | 13.9 % | - | - | - | - | +0.227 | 700 [-663 to 1,825] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 12499 | 49.4 % [48-50] | 17.9 % | 67.9 % | no / no | 52.8 % | no / no | -0.108 [-0.147 to -0.069] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 12608 | 49.1 % [48-50] | 17.8 % | - | - | - | - | -0.045 | -169 [-319 to -10] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 408 | 65.7 % [61-70] | 14.0 % | 66.9 % | no / no | 55.8 % | yes / yes | +0.129 [-0.247 to +0.378] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 409 | 68.0 % [63-72] | 13.9 % | - | - | - | - | +0.223 | 685 [-662 to 1,800] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 12499 | 49.4 % [48-50] | 17.9 % | 67.9 % | no / no | 52.8 % | no / no | -0.108 [-0.147 to -0.069] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 12597 | 49.9 % [49-51] | 17.7 % | - | - | - | - | -0.045 | -169 [-319 to -11] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 13 | 53.8 % [29-77] | 46.2 % | 34.0 % | yes / no | 32.9 % | yes / no | +0.405 [-0.539 to +1.591] | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 1 | 0.0 % [0-79] | 0.0 % | - | - | - | - | -0.284 | -199 [n/a] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 408 | 23.3 % [19-28] | 13.2 % | 46.2 % | no / no | 17.4 % | yes / yes | +0.158 [-0.199 to +0.379] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 409 | 32.8 % [28-38] | 16.1 % | - | - | - | - | +0.305 | 894 [-673 to 2,031] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 12498 | 11.6 % [11-12] | 15.3 % | 44.5 % | no / no | 11.5 % | yes / no | -0.091 [-0.132 to -0.050] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 12776 | 18.5 % [18-19] | 20.9 % | - | - | - | - | -0.032 | -114 [-296 to 67] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 401 | 68.8 % [64-73] | 11.0 % | 74.8 % | no / no | 64.1 % | yes / yes | +0.072 [-0.225 to +0.244] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 401 | 58.4 % [54-63] | 14.2 % | - | - | - | - | +0.252 | 760 [-751 to 1,869] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 11881 | 55.3 % [54-56] | 12.8 % | 73.5 % | no / no | 58.5 % | no / no | -0.089 [-0.120 to -0.058] | - |
| E1 no activation after 14:45 | MODELLED premium | 11882 | 40.9 % [40-42] | 20.2 % | - | - | - | - | -0.033 | -124 [-293 to 48] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 309 | 73.5 % [68-78] | 12.6 % | 74.1 % | no / no | 67.3 % | yes / yes | +0.118 [-0.230 to +0.305] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 309 | 65.0 % [60-70] | 16.5 % | - | - | - | - | +0.325 | 901 [-802 to 2,133] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 8886 | 58.4 % [57-59] | 15.7 % | 73.4 % | no / no | 62.7 % | no / no | -0.104 [-0.137 to -0.069] | - |
| E2 no activation after 12:30 | MODELLED premium | 8886 | 44.5 % [44-46] | 24.5 % | - | - | - | - | -0.045 | -180 [-358 to 13] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 408 | 27.7 % [24-32] | 15.2 % | 43.5 % | no / no | 17.7 % | yes / yes | +0.219 [-0.224 to +0.493] | - |
| X1 A2 + C2 | REAL_OPTION premium | 409 | 31.8 % [28-36] | 16.1 % | - | - | - | - | +0.296 | 930 [-729 to 2,154] |
| X1 A2 + C2 | underlying (MODELLED set) | 12499 | 13.8 % [13-14] | 20.4 % | 43.5 % | no / no | 14.0 % | no / no | -0.099 [-0.146 to -0.050] | - |
| X1 A2 + C2 | MODELLED premium | 12768 | 17.9 % [17-19] | 20.0 % | - | - | - | - | -0.034 | -120 [-306 to 62] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 408 | 27.7 % [24-32] | 15.2 % | 43.5 % | no / no | 17.7 % | yes / yes | +0.184 [-0.225 to +0.441] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 409 | 31.8 % [28-36] | 16.1 % | - | - | - | - | +0.250 | 794 [-672 to 1,869] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 12499 | 13.8 % [13-14] | 20.4 % | 43.5 % | no / no | 14.0 % | no / no | -0.103 [-0.148 to -0.058] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 12768 | 17.9 % [17-19] | 20.0 % | - | - | - | - | -0.040 | -143 [-307 to 20] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 408 | 27.7 % [24-32] | 15.2 % | 43.5 % | no / no | 17.7 % | yes / yes | +0.182 [-0.213 to +0.461] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 409 | 31.8 % [28-36] | 16.1 % | - | - | - | - | +0.233 | 729 [-668 to 1,802] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 12499 | 13.8 % [13-14] | 20.4 % | 43.5 % | no / no | 14.0 % | no / no | -0.108 [-0.154 to -0.062] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 12768 | 17.9 % [17-19] | 20.0 % | - | - | - | - | -0.046 | -165 [-327 to -9] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 401 | 27.9 % [24-32] | 15.5 % | 43.5 % | no / no | 18.0 % | yes / yes | +0.181 [-0.229 to +0.439] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 401 | 32.4 % [28-37] | 16.5 % | - | - | - | - | +0.254 | 806 [-696 to 1,873] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 11882 | 14.4 % [14-15] | 21.4 % | 43.5 % | no / no | 14.7 % | no / no | -0.103 [-0.148 to -0.058] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 11875 | 19.1 % [18-20] | 21.4 % | - | - | - | - | -0.038 | -134 [-306 to 41] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 408 | 53.9 % [49-59] | 14.0 % | 61.1 % | no / no | 45.3 % | yes / yes | +0.105 [-0.214 to +0.318] | - |
| X5 A2 + D4 | REAL_OPTION premium | 409 | 56.7 % [52-61] | 13.9 % | - | - | - | - | +0.177 | 573 [-600 to 1,435] |
| X5 A2 + D4 | underlying (MODELLED set) | 12499 | 37.8 % [37-39] | 18.6 % | 61.1 % | no / no | 40.4 % | no / no | -0.112 [-0.148 to -0.076] | - |
| X5 A2 + D4 | MODELLED premium | 12768 | 38.0 % [37-39] | 18.1 % | - | - | - | - | -0.048 | -173 [-309 to -40] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 401 | 27.9 % [24-32] | 15.5 % | 43.5 % | no / no | 18.0 % | yes / yes | +0.181 [-0.220 to +0.461] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 401 | 32.4 % [28-37] | 16.5 % | - | - | - | - | +0.237 | 740 [-692 to 1,806] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 11882 | 14.4 % [14-15] | 21.4 % | 43.5 % | no / no | 14.7 % | no / no | -0.108 [-0.155 to -0.062] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 11875 | 19.1 % [18-20] | 21.4 % | - | - | - | - | -0.043 | -158 [-329 to 15] |

### D-19 three measures - BANKNIFTY - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.103 [-0.186 to -0.024] | - |
| B0 baseline (live rules) | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | -0.063 | -188 [-629 to 289] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.101 [-0.182 to -0.021] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | -0.031 | -43 [-535 to 446] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.066 [-0.162 to +0.030] | - |
| D2 hold for T3, static stop | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | +0.003 | 54 [-482 to 599] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.086 [-0.155 to -0.019] | - |
| D3 exit all at T1, static stop | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | -0.024 | -38 [-455 to 373] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 192 | 61.5 % [54-68] | 12.0 % | 75.9 % | no / no | 61.5 % | yes / no | -0.099 [-0.173 to -0.030] | - |
| D4 book half at T1, rest live | MODELLED premium | 192 | 41.7 % [35-49] | 21.4 % | - | - | - | - | -0.048 | -144 [-546 to 278] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 192 | 40.6 % [34-48] | 19.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.092 [-0.194 to +0.015] | - |
| A1 re-price at activation | MODELLED premium | 192 | 40.6 % [34-48] | 19.8 % | - | - | - | - | -0.042 | -117 [-578 to 380] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 192 | 40.6 % [34-48] | 19.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.092 [-0.194 to +0.015] | - |
| A2 re-price at activation + theta | MODELLED premium | 192 | 41.1 % [34-48] | 19.8 % | - | - | - | - | -0.042 | -117 [-580 to 379] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 192 | 55.7 % [49-63] | 17.7 % | 66.9 % | no / no | 53.2 % | yes / no | -0.102 [-0.196 to -0.003] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 192 | 54.2 % [47-61] | 18.2 % | - | - | - | - | -0.060 | -193 [-628 to 258] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 192 | 55.7 % [49-63] | 17.7 % | 66.9 % | no / no | 53.2 % | yes / no | -0.102 [-0.196 to -0.003] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 192 | 55.7 % [49-63] | 17.2 % | - | - | - | - | -0.055 | -179 [-608 to 272] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 192 | 8.3 % [5-13] | 16.7 % | 43.8 % | no / no | 10.0 % | no / no | -0.089 [-0.181 to +0.002] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 192 | 17.7 % [13-24] | 22.9 % | - | - | - | - | -0.054 | -191 [-664 to 311] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 191 | 61.3 % [54-68] | 12.0 % | 75.9 % | no / no | 61.7 % | no / no | -0.105 [-0.186 to -0.027] | - |
| E1 no activation after 14:45 | MODELLED premium | 191 | 41.9 % [35-49] | 21.5 % | - | - | - | - | -0.064 | -195 [-644 to 265] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 143 | 65.0 % [57-72] | 14.7 % | 75.7 % | no / no | 66.0 % | no / no | -0.099 [-0.200 to +0.009] | - |
| E2 no activation after 12:30 | MODELLED premium | 143 | 47.6 % [40-56] | 25.9 % | - | - | - | - | -0.057 | -172 [-722 to 413] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 192 | 13.0 % [9-18] | 21.4 % | 43.5 % | no / no | 15.2 % | no / no | -0.101 [-0.207 to +0.010] | - |
| X1 A2 + C2 | MODELLED premium | 192 | 17.7 % [13-24] | 21.4 % | - | - | - | - | -0.037 | -135 [-615 to 366] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 192 | 13.0 % [9-18] | 21.4 % | 43.5 % | no / no | 15.2 % | no / no | -0.107 [-0.208 to -0.003] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 192 | 17.7 % [13-24] | 21.4 % | - | - | - | - | -0.051 | -188 [-623 to 268] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 192 | 13.0 % [9-18] | 21.4 % | 43.5 % | no / no | 15.2 % | no / no | -0.092 [-0.197 to +0.013] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 192 | 17.7 % [13-24] | 21.4 % | - | - | - | - | -0.003 | 40 [-452 to 514] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 191 | 13.1 % [9-19] | 21.5 % | 43.5 % | no / no | 15.3 % | no / no | -0.109 [-0.215 to -0.008] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 191 | 17.8 % [13-24] | 21.5 % | - | - | - | - | -0.053 | -195 [-651 to 261] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 192 | 40.6 % [34-48] | 19.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.099 [-0.192 to -0.006] | - |
| X5 A2 + D4 | MODELLED premium | 192 | 41.1 % [34-48] | 19.8 % | - | - | - | - | -0.034 | -103 [-514 to 314] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 191 | 13.1 % [9-19] | 21.5 % | 43.5 % | no / no | 15.3 % | no / no | -0.094 [-0.204 to +0.011] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 191 | 17.8 % [13-24] | 21.5 % | - | - | - | - | -0.004 | 34 [-460 to 521] |

### D-19 three measures - BANKNIFTY - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.162 [-0.304 to -0.015] | - |
| B0 baseline (live rules) | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.198 | -859 [-1,835 to 143] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.162 [-0.304 to -0.015] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.221 | -960 [-1,928 to 69] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.218 [-0.363 to -0.065] | - |
| D2 hold for T3, static stop | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.210 | -924 [-1,895 to 106] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.189 [-0.313 to -0.070] | - |
| D3 exit all at T1, static stop | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.253 | -1,193 [-2,016 to -377] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 61 | 45.9 % [34-58] | 13.1 % | 75.2 % | no / no | 54.6 % | no / no | -0.177 [-0.309 to -0.052] | - |
| D4 book half at T1, rest live | MODELLED premium | 61 | 24.6 % [16-37] | 27.9 % | - | - | - | - | -0.211 | -964 [-1,857 to -91] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 61 | 23.0 % [14-35] | 26.2 % | 61.1 % | no / no | 35.3 % | no / no | -0.249 [-0.424 to -0.074] | - |
| A1 re-price at activation | MODELLED premium | 61 | 24.6 % [16-37] | 26.2 % | - | - | - | - | -0.181 | -802 [-1,758 to 216] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 61 | 23.0 % [14-35] | 26.2 % | 61.1 % | no / no | 35.3 % | no / no | -0.249 [-0.424 to -0.074] | - |
| A2 re-price at activation + theta | MODELLED premium | 61 | 24.6 % [16-37] | 26.2 % | - | - | - | - | -0.181 | -805 [-1,758 to 211] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 61 | 32.8 % [22-45] | 26.2 % | 67.6 % | no / no | 48.0 % | no / no | -0.251 [-0.417 to -0.086] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 61 | 32.8 % [22-45] | 24.6 % | - | - | - | - | -0.184 | -821 [-1,733 to 147] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 61 | 32.8 % [22-45] | 26.2 % | 67.6 % | no / no | 48.0 % | no / no | -0.251 [-0.417 to -0.086] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 61 | 34.4 % [24-47] | 23.0 % | - | - | - | - | -0.183 | -820 [-1,724 to 141] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 61 | 3.3 % [1-11] | 16.4 % | 43.5 % | no / no | 5.5 % | no / no | -0.182 [-0.355 to +0.012] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 61 | 6.6 % [3-16] | 27.9 % | - | - | - | - | -0.152 | -652 [-1,754 to 592] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 60 | 46.7 % [35-59] | 13.3 % | 75.2 % | no / no | 55.3 % | no / no | -0.159 [-0.307 to -0.011] | - |
| E1 no activation after 14:45 | MODELLED premium | 60 | 25.0 % [16-37] | 28.3 % | - | - | - | - | -0.193 | -836 [-1,781 to 169] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 44 | 47.7 % [34-62] | 18.2 % | 73.8 % | no / no | 57.5 % | no / no | -0.217 [-0.393 to -0.030] | - |
| E2 no activation after 12:30 | MODELLED premium | 44 | 25.0 % [15-39] | 38.6 % | - | - | - | - | -0.286 | -1,206 [-2,353 to 81] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 61 | 6.6 % [3-16] | 26.2 % | 43.5 % | no / no | 9.6 % | no / no | -0.200 [-0.404 to +0.031] | - |
| X1 A2 + C2 | MODELLED premium | 61 | 6.6 % [3-16] | 26.2 % | - | - | - | - | -0.138 | -607 [-1,706 to 696] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 61 | 6.6 % [3-16] | 26.2 % | 43.5 % | no / no | 9.6 % | no / no | -0.226 [-0.412 to -0.038] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 61 | 6.6 % [3-16] | 26.2 % | - | - | - | - | -0.173 | -781 [-1,756 to 320] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 61 | 6.6 % [3-16] | 26.2 % | 43.5 % | no / no | 9.6 % | no / no | -0.264 [-0.436 to -0.090] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 61 | 6.6 % [3-16] | 26.2 % | - | - | - | - | -0.219 | -1,008 [-1,905 to -73] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 60 | 6.7 % [3-16] | 26.7 % | 43.5 % | no / no | 9.8 % | no / no | -0.223 [-0.418 to -0.025] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 60 | 6.7 % [3-16] | 26.7 % | - | - | - | - | -0.168 | -757 [-1,734 to 301] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 61 | 23.0 % [14-35] | 26.2 % | 61.1 % | no / no | 35.3 % | no / no | -0.267 [-0.431 to -0.110] | - |
| X5 A2 + D4 | MODELLED premium | 61 | 24.6 % [16-37] | 26.2 % | - | - | - | - | -0.195 | -915 [-1,800 to -18] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 60 | 6.7 % [3-16] | 26.7 % | 43.5 % | no / no | 9.8 % | no / no | -0.261 [-0.443 to -0.083] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 60 | 6.7 % [3-16] | 26.7 % | - | - | - | - | -0.214 | -988 [-1,946 to -54] |

### D-19 three measures - BANKNIFTY_PRE_2024-11-20 - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 18 | 61.1 % [39-80] | 5.6 % | 75.2 % | no / no | 59.5 % | yes / no | -0.002 [-0.232 to +0.227] | - |
| B0 baseline (live rules) | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | -0.117 | -565 [-1,966 to 1,121] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 18 | 61.1 % [39-80] | 5.6 % | 75.2 % | no / no | 59.5 % | yes / no | -0.002 [-0.232 to +0.227] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | +0.009 | -44 [-1,603 to 1,704] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 18 | 61.1 % [39-80] | 5.6 % | 75.2 % | no / no | 59.5 % | yes / no | -0.016 [-0.284 to +0.251] | - |
| D2 hold for T3, static stop | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | +0.142 | 547 [-1,241 to 2,500] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 18 | 61.1 % [39-80] | 5.6 % | 75.2 % | no / no | 59.5 % | yes / no | +0.013 [-0.181 to +0.172] | - |
| D3 exit all at T1, static stop | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | +0.098 | 324 [-1,148 to 1,688] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 18 | 61.1 % [39-80] | 5.6 % | 75.2 % | no / no | 59.5 % | yes / no | +0.003 [-0.203 to +0.179] | - |
| D4 book half at T1, rest live | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | -0.061 | -331 [-1,675 to 1,061] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 18 | 38.9 % [20-61] | 11.1 % | 61.1 % | no / no | 41.1 % | no / no | -0.002 [-0.350 to +0.372] | - |
| A1 re-price at activation | MODELLED premium | 18 | 38.9 % [20-61] | 11.1 % | - | - | - | - | -0.034 | -191 [-1,809 to 1,714] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 18 | 38.9 % [20-61] | 11.1 % | 61.1 % | no / no | 41.1 % | no / no | -0.002 [-0.350 to +0.372] | - |
| A2 re-price at activation + theta | MODELLED premium | 15 | 33.3 % [15-58] | 13.3 % | - | - | - | - | +0.018 | 30 [-1,841 to 2,172] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 18 | 50.0 % [29-71] | 11.1 % | 67.2 % | no / no | 52.6 % | no / no | -0.045 [-0.360 to +0.279] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | -0.072 | -382 [-1,809 to 1,186] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 18 | 50.0 % [29-71] | 11.1 % | 67.2 % | no / no | 52.6 % | no / no | -0.045 [-0.360 to +0.279] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 15 | 46.7 % [25-70] | 13.3 % | - | - | - | - | -0.028 | -198 [-1,839 to 1,556] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 18 | 16.7 % [6-39] | 11.1 % | 43.5 % | no / no | 8.4 % | yes / no | +0.043 [-0.274 to +0.378] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 18 | 22.2 % [9-45] | 11.1 % | - | - | - | - | +0.096 | 383 [-1,742 to 3,073] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 18 | 61.1 % [39-80] | 5.6 % | 75.2 % | no / no | 59.5 % | yes / no | -0.002 [-0.232 to +0.227] | - |
| E1 no activation after 14:45 | MODELLED premium | 18 | 50.0 % [29-71] | 11.1 % | - | - | - | - | -0.117 | -565 [-1,966 to 1,121] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 14 | 64.3 % [39-84] | 7.1 % | 74.8 % | no / no | 63.2 % | yes / no | +0.045 [-0.227 to +0.310] | - |
| E2 no activation after 12:30 | MODELLED premium | 14 | 50.0 % [27-73] | 14.3 % | - | - | - | - | -0.101 | -499 [-2,128 to 1,585] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 18 | 16.7 % [6-39] | 11.1 % | 43.5 % | no / no | 13.8 % | yes / no | +0.012 [-0.361 to +0.439] | - |
| X1 A2 + C2 | MODELLED premium | 15 | 26.7 % [11-52] | 13.3 % | - | - | - | - | +0.210 | 943 [-1,359 to 3,768] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 18 | 16.7 % [6-39] | 11.1 % | 43.5 % | no / no | 13.8 % | yes / no | -0.004 [-0.353 to +0.367] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 15 | 26.7 % [11-52] | 13.3 % | - | - | - | - | +0.125 | 529 [-1,493 to 2,839] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 18 | 16.7 % [6-39] | 11.1 % | 43.5 % | no / no | 13.8 % | yes / no | +0.041 [-0.302 to +0.371] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 15 | 26.7 % [11-52] | 13.3 % | - | - | - | - | +0.121 | 465 [-1,396 to 2,439] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 18 | 16.7 % [6-39] | 11.1 % | 43.5 % | no / no | 13.8 % | yes / no | -0.004 [-0.353 to +0.367] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 15 | 26.7 % [11-52] | 13.3 % | - | - | - | - | +0.125 | 529 [-1,493 to 2,839] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 18 | 38.9 % [20-61] | 11.1 % | 61.1 % | no / no | 41.1 % | no / no | -0.034 [-0.339 to +0.268] | - |
| X5 A2 + D4 | MODELLED premium | 15 | 33.3 % [15-58] | 13.3 % | - | - | - | - | -0.006 | -98 [-1,690 to 1,607] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 18 | 16.7 % [6-39] | 11.1 % | 43.5 % | no / no | 13.8 % | yes / no | +0.041 [-0.302 to +0.371] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 15 | 26.7 % [11-52] | 13.3 % | - | - | - | - | +0.121 | 465 [-1,396 to 2,439] |

### D-19 three measures - BANKNIFTY_PRE_2024-11-20 - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |

### D-19 three measures - FINNIFTY - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 185 | 62.7 % [56-69] | 11.4 % | 76.3 % | no / no | 61.8 % | yes / no | -0.050 [-0.136 to +0.034] | - |
| B0 baseline (live rules) | MODELLED premium | 185 | 43.8 % [37-51] | 17.3 % | - | - | - | - | +0.044 | 178 [-291 to 675] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 185 | 62.7 % [56-69] | 11.4 % | 76.3 % | no / no | 61.8 % | yes / no | -0.050 [-0.136 to +0.034] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 185 | 43.8 % [37-51] | 17.3 % | - | - | - | - | +0.062 | 239 [-260 to 767] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 185 | 62.7 % [56-69] | 11.4 % | 76.3 % | no / no | 61.8 % | yes / no | -0.029 [-0.134 to +0.072] | - |
| D2 hold for T3, static stop | MODELLED premium | 185 | 43.8 % [37-51] | 17.3 % | - | - | - | - | +0.078 | 315 [-224 to 879] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 185 | 62.7 % [56-69] | 11.4 % | 76.3 % | no / no | 61.8 % | yes / no | -0.067 [-0.137 to -0.001] | - |
| D3 exit all at T1, static stop | MODELLED premium | 185 | 43.8 % [37-51] | 17.3 % | - | - | - | - | +0.022 | 103 [-289 to 505] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 185 | 62.7 % [56-69] | 11.4 % | 76.3 % | no / no | 61.8 % | yes / no | -0.062 [-0.136 to +0.010] | - |
| D4 book half at T1, rest live | MODELLED premium | 185 | 43.8 % [37-51] | 17.3 % | - | - | - | - | +0.026 | 119 [-280 to 531] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 185 | 44.3 % [37-52] | 17.3 % | 61.1 % | no / no | 41.9 % | yes / no | -0.015 [-0.123 to +0.097] | - |
| A1 re-price at activation | MODELLED premium | 185 | 43.2 % [36-50] | 17.3 % | - | - | - | - | +0.044 | 196 [-283 to 699] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 185 | 44.3 % [37-52] | 17.3 % | 61.1 % | no / no | 41.9 % | yes / no | -0.015 [-0.123 to +0.097] | - |
| A2 re-price at activation + theta | MODELLED premium | 185 | 44.3 % [37-52] | 17.3 % | - | - | - | - | +0.039 | 178 [-291 to 670] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 185 | 55.1 % [48-62] | 16.2 % | 67.2 % | no / no | 53.2 % | yes / no | -0.023 [-0.126 to +0.086] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 185 | 54.6 % [47-62] | 16.8 % | - | - | - | - | +0.036 | 148 [-312 to 621] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 185 | 55.1 % [48-62] | 16.2 % | 67.2 % | no / no | 53.2 % | yes / no | -0.023 [-0.126 to +0.086] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 185 | 56.2 % [49-63] | 15.7 % | - | - | - | - | +0.038 | 157 [-299 to 632] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 185 | 11.9 % [8-17] | 14.6 % | 43.5 % | no / no | 9.2 % | yes / no | -0.045 [-0.140 to +0.054] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 185 | 21.6 % [16-28] | 18.4 % | - | - | - | - | +0.073 | 279 [-218 to 814] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 183 | 62.8 % [56-70] | 11.5 % | 76.3 % | no / no | 62.1 % | yes / no | -0.051 [-0.135 to +0.029] | - |
| E1 no activation after 14:45 | MODELLED premium | 183 | 44.3 % [37-52] | 17.5 % | - | - | - | - | +0.045 | 183 [-315 to 677] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 136 | 68.4 % [60-76] | 14.0 % | 76.0 % | no / no | 66.7 % | yes / no | -0.046 [-0.150 to +0.050] | - |
| E2 no activation after 12:30 | MODELLED premium | 136 | 50.0 % [42-58] | 19.9 % | - | - | - | - | +0.085 | 321 [-269 to 920] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 185 | 16.8 % [12-23] | 19.5 % | 43.5 % | no / no | 14.7 % | yes / no | -0.014 [-0.124 to +0.103] | - |
| X1 A2 + C2 | MODELLED premium | 185 | 20.5 % [15-27] | 18.4 % | - | - | - | - | +0.069 | 276 [-238 to 821] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 185 | 16.8 % [12-23] | 19.5 % | 43.5 % | no / no | 14.7 % | yes / no | -0.018 [-0.126 to +0.094] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 185 | 20.5 % [15-27] | 18.4 % | - | - | - | - | +0.050 | 201 [-272 to 702] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 185 | 16.8 % [12-23] | 19.5 % | 43.5 % | no / no | 14.7 % | yes / no | -0.035 [-0.150 to +0.077] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 185 | 20.5 % [15-27] | 18.4 % | - | - | - | - | +0.050 | 223 [-252 to 708] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 183 | 16.9 % [12-23] | 19.7 % | 43.5 % | no / no | 14.9 % | yes / no | -0.019 [-0.129 to +0.089] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 183 | 20.8 % [16-27] | 18.6 % | - | - | - | - | +0.050 | 205 [-290 to 684] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 185 | 44.3 % [37-52] | 17.3 % | 61.1 % | no / no | 41.9 % | yes / no | -0.032 [-0.127 to +0.065] | - |
| X5 A2 + D4 | MODELLED premium | 185 | 44.3 % [37-52] | 17.3 % | - | - | - | - | +0.026 | 129 [-286 to 544] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 183 | 16.9 % [12-23] | 19.7 % | 43.5 % | no / no | 14.9 % | yes / no | -0.035 [-0.152 to +0.072] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 183 | 20.8 % [16-27] | 18.6 % | - | - | - | - | +0.050 | 228 [-257 to 706] |

### D-19 three measures - FINNIFTY - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 64 | 53.1 % [41-65] | 12.5 % | 75.6 % | no / no | 54.7 % | no / no | -0.054 [-0.211 to +0.101] | - |
| B0 baseline (live rules) | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.027 | -147 [-1,117 to 835] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 64 | 53.1 % [41-65] | 12.5 % | 75.6 % | no / no | 54.7 % | no / no | -0.054 [-0.211 to +0.101] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.059 | -274 [-1,252 to 703] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 64 | 53.1 % [41-65] | 12.5 % | 75.6 % | no / no | 54.7 % | no / no | -0.113 [-0.271 to +0.047] | - |
| D2 hold for T3, static stop | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.083 | -433 [-1,405 to 566] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 64 | 53.1 % [41-65] | 12.5 % | 75.6 % | no / no | 54.7 % | no / no | -0.117 [-0.236 to -0.007] | - |
| D3 exit all at T1, static stop | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.121 | -588 [-1,371 to 132] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 64 | 53.1 % [41-65] | 12.5 % | 75.6 % | no / no | 54.7 % | no / no | -0.088 [-0.222 to +0.036] | - |
| D4 book half at T1, rest live | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.062 | -315 [-1,145 to 487] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 64 | 28.1 % [19-40] | 20.3 % | 61.1 % | no / no | 34.5 % | no / no | -0.071 [-0.256 to +0.115] | - |
| A1 re-price at activation | MODELLED premium | 64 | 28.1 % [19-40] | 21.9 % | - | - | - | - | -0.037 | -184 [-1,150 to 809] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 64 | 28.1 % [19-40] | 20.3 % | 61.1 % | no / no | 34.5 % | no / no | -0.071 [-0.256 to +0.115] | - |
| A2 re-price at activation + theta | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.037 | -189 [-1,155 to 804] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 64 | 40.6 % [30-53] | 20.3 % | 68.0 % | no / no | 47.6 % | no / no | -0.094 [-0.266 to +0.078] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 64 | 42.2 % [31-54] | 20.3 % | - | - | - | - | -0.034 | -247 [-1,132 to 638] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 64 | 40.6 % [30-53] | 20.3 % | 68.0 % | no / no | 47.6 % | no / no | -0.094 [-0.266 to +0.078] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 64 | 43.8 % [32-56] | 20.3 % | - | - | - | - | -0.031 | -230 [-1,116 to 656] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 64 | 9.4 % [4-19] | 15.6 % | 44.4 % | no / no | 6.4 % | yes / no | -0.070 [-0.245 to +0.114] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 64 | 14.1 % [8-25] | 25.0 % | - | - | - | - | +0.024 | 83 [-992 to 1,214] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 60 | 56.7 % [44-68] | 13.3 % | 75.6 % | no / no | 56.9 % | no / no | -0.044 [-0.197 to +0.117] | - |
| E1 no activation after 14:45 | MODELLED premium | 60 | 31.7 % [21-44] | 23.3 % | - | - | - | - | -0.013 | -83 [-1,060 to 983] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 45 | 60.0 % [46-73] | 15.6 % | 74.1 % | no / no | 57.6 % | yes / no | +0.008 [-0.200 to +0.218] | - |
| E2 no activation after 12:30 | MODELLED premium | 45 | 37.8 % [25-52] | 24.4 % | - | - | - | - | +0.050 | 100 [-1,161 to 1,412] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 64 | 12.5 % [6-23] | 21.9 % | 43.5 % | no / no | 8.9 % | yes / no | -0.030 [-0.240 to +0.196] | - |
| X1 A2 + C2 | MODELLED premium | 64 | 14.1 % [8-25] | 25.0 % | - | - | - | - | +0.024 | 85 [-1,016 to 1,259] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 64 | 12.5 % [6-23] | 21.9 % | 43.5 % | no / no | 8.9 % | yes / no | -0.063 [-0.253 to +0.136] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 64 | 14.1 % [8-25] | 25.0 % | - | - | - | - | -0.019 | -135 [-1,092 to 865] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 64 | 12.5 % [6-23] | 21.9 % | 43.5 % | no / no | 8.9 % | yes / no | -0.133 [-0.304 to +0.047] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 64 | 14.1 % [8-25] | 25.0 % | - | - | - | - | -0.126 | -679 [-1,570 to 215] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 60 | 13.3 % [7-24] | 23.3 % | 43.5 % | no / no | 9.4 % | yes / no | -0.051 [-0.242 to +0.156] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 60 | 15.0 % [8-26] | 26.7 % | - | - | - | - | -0.005 | -70 [-1,072 to 1,013] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 64 | 28.1 % [19-40] | 20.3 % | 61.1 % | no / no | 34.5 % | no / no | -0.108 [-0.270 to +0.047] | - |
| X5 A2 + D4 | MODELLED premium | 64 | 29.7 % [20-42] | 21.9 % | - | - | - | - | -0.066 | -343 [-1,194 to 470] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 60 | 13.3 % [7-24] | 23.3 % | 43.5 % | no / no | 9.4 % | yes / no | -0.126 [-0.304 to +0.067] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 60 | 15.0 % [8-26] | 26.7 % | - | - | - | - | -0.118 | -650 [-1,579 to 333] |

### D-19 three measures - FINNIFTY_PRE_2024-11-20 - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 22 | 59.1 % [39-77] | 9.1 % | 74.5 % | no / no | 59.2 % | no / no | -0.025 [-0.244 to +0.259] | - |
| B0 baseline (live rules) | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.049 | -296 [-1,715 to 1,483] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 22 | 59.1 % [39-77] | 9.1 % | 74.5 % | no / no | 59.2 % | no / no | -0.025 [-0.244 to +0.259] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.122 | -588 [-2,075 to 1,337] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 22 | 59.1 % [39-77] | 9.1 % | 74.5 % | no / no | 59.2 % | no / no | -0.157 [-0.431 to +0.186] | - |
| D2 hold for T3, static stop | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.109 | -516 [-2,028 to 1,440] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 22 | 59.1 % [39-77] | 9.1 % | 74.5 % | no / no | 59.2 % | no / no | -0.049 [-0.218 to +0.134] | - |
| D3 exit all at T1, static stop | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.116 | -578 [-1,837 to 900] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 22 | 59.1 % [39-77] | 9.1 % | 74.5 % | no / no | 59.2 % | no / no | -0.040 [-0.229 to +0.184] | - |
| D4 book half at T1, rest live | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.080 | -428 [-1,653 to 996] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 22 | 40.9 % [23-61] | 27.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.205 [-0.519 to +0.191] | - |
| A1 re-price at activation | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.048 | -288 [-1,736 to 1,536] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 22 | 40.9 % [23-61] | 27.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.205 [-0.519 to +0.191] | - |
| A2 re-price at activation + theta | MODELLED premium | 21 | 38.1 % [21-59] | 28.6 % | - | - | - | - | -0.075 | -396 [-1,804 to 1,417] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 22 | 45.5 % [27-65] | 27.3 % | 66.6 % | no / no | 52.0 % | no / no | -0.267 [-0.520 to +0.047] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 22 | 50.0 % [31-69] | 22.7 % | - | - | - | - | -0.128 | -627 [-1,718 to 656] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 22 | 45.5 % [27-65] | 27.3 % | 66.6 % | no / no | 52.0 % | no / no | -0.267 [-0.520 to +0.047] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 20 | 45.0 % [26-66] | 25.0 % | - | - | - | - | -0.164 | -778 [-1,929 to 570] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 22 | 9.1 % [2-28] | 18.2 % | 43.5 % | no / no | 10.2 % | no / no | -0.156 [-0.441 to +0.214] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 22 | 9.1 % [2-28] | 27.3 % | - | - | - | - | -0.041 | -261 [-1,751 to 1,644] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 22 | 59.1 % [39-77] | 9.1 % | 74.5 % | no / no | 59.2 % | no / no | -0.025 [-0.244 to +0.259] | - |
| E1 no activation after 14:45 | MODELLED premium | 22 | 40.9 % [23-61] | 27.3 % | - | - | - | - | -0.049 | -296 [-1,715 to 1,483] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 17 | 58.8 % [36-78] | 11.8 % | 75.9 % | no / no | 62.7 % | no / no | -0.143 [-0.370 to +0.131] | - |
| E2 no activation after 12:30 | MODELLED premium | 17 | 35.3 % [17-59] | 35.3 % | - | - | - | - | -0.220 | -1,010 [-2,386 to 717] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 22 | 9.1 % [2-28] | 27.3 % | 43.5 % | no / no | 15.4 % | no / no | -0.205 [-0.518 to +0.185] | - |
| X1 A2 + C2 | MODELLED premium | 21 | 9.5 % [3-29] | 28.6 % | - | - | - | - | -0.056 | -316 [-1,793 to 1,567] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 22 | 9.1 % [2-28] | 27.3 % | 43.5 % | no / no | 15.4 % | no / no | -0.227 [-0.525 to +0.144] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 21 | 9.5 % [3-29] | 28.6 % | - | - | - | - | -0.105 | -525 [-1,829 to 1,056] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 22 | 9.1 % [2-28] | 27.3 % | 43.5 % | no / no | 15.4 % | no / no | -0.228 [-0.514 to +0.123] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 21 | 9.5 % [3-29] | 28.6 % | - | - | - | - | -0.226 | -1,050 [-2,353 to 475] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 22 | 9.1 % [2-28] | 27.3 % | 43.5 % | no / no | 15.4 % | no / no | -0.227 [-0.525 to +0.144] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 21 | 9.5 % [3-29] | 28.6 % | - | - | - | - | -0.105 | -525 [-1,829 to 1,056] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 22 | 40.9 % [23-61] | 27.3 % | 61.1 % | no / no | 42.4 % | no / no | -0.216 [-0.502 to +0.122] | - |
| X5 A2 + D4 | MODELLED premium | 21 | 38.1 % [21-59] | 28.6 % | - | - | - | - | -0.110 | -542 [-1,777 to 875] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 22 | 9.1 % [2-28] | 27.3 % | 43.5 % | no / no | 15.4 % | no / no | -0.228 [-0.514 to +0.123] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 21 | 9.5 % [3-29] | 28.6 % | - | - | - | - | -0.226 | -1,050 [-2,353 to 475] |

### D-19 three measures - FINNIFTY_PRE_2024-11-20 - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |

### D-19 three measures - MIDCPNIFTY - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 178 | 66.3 % [59-73] | 8.4 % | 77.6 % | no / no | 58.7 % | yes / yes | +0.048 [-0.032 to +0.134] | - |
| B0 baseline (live rules) | MODELLED premium | 178 | 43.8 % [37-51] | 19.7 % | - | - | - | - | +0.124 | 593 [-100 to 1,333] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 178 | 66.3 % [59-73] | 8.4 % | 77.6 % | no / no | 58.7 % | yes / yes | +0.053 [-0.029 to +0.142] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 178 | 43.8 % [37-51] | 19.7 % | - | - | - | - | +0.129 | 583 [-163 to 1,361] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 178 | 66.3 % [59-73] | 8.4 % | 77.6 % | no / no | 58.7 % | yes / yes | +0.034 [-0.064 to +0.132] | - |
| D2 hold for T3, static stop | MODELLED premium | 178 | 43.8 % [37-51] | 19.7 % | - | - | - | - | +0.119 | 514 [-240 to 1,307] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 178 | 66.3 % [59-73] | 8.4 % | 77.6 % | no / no | 58.7 % | yes / yes | -0.020 [-0.082 to +0.041] | - |
| D3 exit all at T1, static stop | MODELLED premium | 178 | 43.8 % [37-51] | 19.7 % | - | - | - | - | -0.003 | -80 [-638 to 486] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 178 | 66.3 % [59-73] | 8.4 % | 77.6 % | no / no | 58.7 % | yes / yes | +0.009 [-0.059 to +0.080] | - |
| D4 book half at T1, rest live | MODELLED premium | 178 | 43.8 % [37-51] | 19.7 % | - | - | - | - | +0.062 | 272 [-325 to 902] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 178 | 43.3 % [36-51] | 18.5 % | 61.1 % | no / no | 36.6 % | yes / no | +0.036 [-0.082 to +0.158] | - |
| A1 re-price at activation | MODELLED premium | 178 | 42.7 % [36-50] | 18.0 % | - | - | - | - | +0.121 | 588 [-120 to 1,343] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 178 | 43.3 % [36-51] | 18.5 % | 61.1 % | no / no | 36.6 % | yes / no | +0.036 [-0.082 to +0.158] | - |
| A2 re-price at activation + theta | MODELLED premium | 178 | 43.8 % [37-51] | 18.0 % | - | - | - | - | +0.121 | 587 [-127 to 1,351] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 178 | 55.6 % [48-63] | 17.4 % | 67.1 % | no / no | 47.9 % | yes / yes | +0.035 [-0.082 to +0.150] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 178 | 54.5 % [47-62] | 16.9 % | - | - | - | - | +0.103 | 515 [-176 to 1,251] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 178 | 55.6 % [48-63] | 17.4 % | 67.1 % | no / no | 47.9 % | yes / yes | +0.035 [-0.082 to +0.150] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 178 | 55.6 % [48-63] | 16.9 % | - | - | - | - | +0.104 | 518 [-177 to 1,256] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 178 | 9.6 % [6-15] | 13.5 % | 44.4 % | no / no | 7.7 % | yes / no | +0.042 [-0.060 to +0.139] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 178 | 24.2 % [18-31] | 21.3 % | - | - | - | - | +0.091 | 424 [-274 to 1,180] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 176 | 66.5 % [59-73] | 8.5 % | 77.6 % | no / no | 58.8 % | yes / yes | +0.049 [-0.035 to +0.134] | - |
| E1 no activation after 14:45 | MODELLED premium | 176 | 44.3 % [37-52] | 19.9 % | - | - | - | - | +0.125 | 596 [-107 to 1,351] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 133 | 69.9 % [62-77] | 11.3 % | 77.8 % | no / no | 64.1 % | yes / no | +0.038 [-0.065 to +0.140] | - |
| E2 no activation after 12:30 | MODELLED premium | 133 | 46.6 % [38-55] | 23.3 % | - | - | - | - | +0.121 | 587 [-340 to 1,491] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 178 | 18.0 % [13-24] | 20.2 % | 43.5 % | no / no | 11.2 % | yes / yes | +0.044 [-0.080 to +0.171] | - |
| X1 A2 + C2 | MODELLED premium | 178 | 23.0 % [18-30] | 19.1 % | - | - | - | - | +0.087 | 414 [-305 to 1,180] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 178 | 18.0 % [13-24] | 20.2 % | 43.5 % | no / no | 11.2 % | yes / yes | +0.043 [-0.077 to +0.162] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 178 | 23.0 % [18-30] | 19.1 % | - | - | - | - | +0.088 | 416 [-280 to 1,152] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 178 | 18.0 % [13-24] | 20.2 % | 43.5 % | no / no | 11.2 % | yes / yes | +0.040 [-0.077 to +0.161] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 178 | 23.0 % [18-30] | 19.1 % | - | - | - | - | +0.095 | 396 [-304 to 1,128] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 176 | 18.2 % [13-24] | 20.5 % | 43.5 % | no / no | 11.3 % | yes / yes | +0.044 [-0.075 to +0.171] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 176 | 23.3 % [18-30] | 19.3 % | - | - | - | - | +0.090 | 416 [-269 to 1,155] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 178 | 43.3 % [36-51] | 18.5 % | 61.1 % | no / no | 36.6 % | yes / no | -0.005 [-0.110 to +0.098] | - |
| X5 A2 + D4 | MODELLED premium | 178 | 43.8 % [37-51] | 18.0 % | - | - | - | - | +0.064 | 281 [-338 to 912] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 176 | 18.2 % [13-24] | 20.5 % | 43.5 % | no / no | 11.3 % | yes / yes | +0.041 [-0.078 to +0.167] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 176 | 23.3 % [18-30] | 19.3 % | - | - | - | - | +0.096 | 397 [-327 to 1,153] |

### D-19 three measures - MIDCPNIFTY - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 67 | 53.7 % [42-65] | 11.9 % | 75.6 % | no / no | 55.2 % | no / no | -0.132 [-0.257 to -0.001] | - |
| B0 baseline (live rules) | MODELLED premium | 67 | 34.3 % [24-46] | 23.9 % | - | - | - | - | -0.060 | -261 [-1,230 to 782] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 67 | 53.7 % [42-65] | 11.9 % | 75.6 % | no / no | 55.2 % | no / no | -0.132 [-0.257 to -0.001] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 67 | 34.3 % [24-46] | 23.9 % | - | - | - | - | -0.065 | -316 [-1,339 to 765] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 67 | 53.7 % [42-65] | 11.9 % | 75.6 % | no / no | 55.2 % | no / no | -0.169 [-0.317 to -0.020] | - |
| D2 hold for T3, static stop | MODELLED premium | 67 | 34.3 % [24-46] | 23.9 % | - | - | - | - | -0.125 | -613 [-1,668 to 502] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 67 | 53.7 % [42-65] | 11.9 % | 75.6 % | no / no | 55.2 % | no / no | -0.104 [-0.222 to +0.008] | - |
| D3 exit all at T1, static stop | MODELLED premium | 67 | 34.3 % [24-46] | 23.9 % | - | - | - | - | -0.107 | -567 [-1,422 to 281] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 67 | 53.7 % [42-65] | 11.9 % | 75.6 % | no / no | 55.2 % | no / no | -0.120 [-0.238 to -0.004] | - |
| D4 book half at T1, rest live | MODELLED premium | 67 | 34.3 % [24-46] | 23.9 % | - | - | - | - | -0.081 | -387 [-1,257 to 490] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 67 | 34.3 % [24-46] | 17.9 % | 61.1 % | no / no | 35.8 % | no / no | -0.054 [-0.218 to +0.121] | - |
| A1 re-price at activation | MODELLED premium | 67 | 32.8 % [23-45] | 22.4 % | - | - | - | - | -0.044 | -164 [-1,180 to 890] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 67 | 34.3 % [24-46] | 17.9 % | 61.1 % | no / no | 35.8 % | no / no | -0.054 [-0.218 to +0.121] | - |
| A2 re-price at activation + theta | MODELLED premium | 67 | 32.8 % [23-45] | 22.4 % | - | - | - | - | -0.044 | -164 [-1,180 to 890] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 67 | 43.3 % [32-55] | 14.9 % | 66.8 % | no / no | 46.4 % | no / no | -0.077 [-0.229 to +0.088] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 67 | 41.8 % [31-54] | 19.4 % | - | - | - | - | -0.053 | -230 [-1,164 to 787] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 67 | 43.3 % [32-55] | 14.9 % | 66.8 % | no / no | 46.4 % | no / no | -0.077 [-0.229 to +0.088] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 67 | 41.8 % [31-54] | 19.4 % | - | - | - | - | -0.053 | -232 [-1,164 to 785] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 67 | 6.0 % [2-14] | 17.9 % | 43.5 % | no / no | 5.3 % | yes / no | -0.103 [-0.262 to +0.066] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 67 | 11.9 % [6-22] | 28.4 % | - | - | - | - | -0.047 | -197 [-1,266 to 984] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 66 | 54.5 % [43-66] | 12.1 % | 75.6 % | no / no | 55.7 % | no / no | -0.128 [-0.258 to -0.006] | - |
| E1 no activation after 14:45 | MODELLED premium | 66 | 34.8 % [24-47] | 24.2 % | - | - | - | - | -0.054 | -227 [-1,230 to 811] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 52 | 55.8 % [42-68] | 15.4 % | 74.7 % | no / no | 59.5 % | no / no | -0.177 [-0.323 to -0.016] | - |
| E2 no activation after 12:30 | MODELLED premium | 52 | 34.6 % [23-48] | 30.8 % | - | - | - | - | -0.089 | -443 [-1,641 to 814] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 67 | 9.0 % [4-18] | 20.9 % | 43.5 % | no / no | 9.7 % | no / no | -0.044 [-0.226 to +0.156] | - |
| X1 A2 + C2 | MODELLED premium | 67 | 11.9 % [6-22] | 25.4 % | - | - | - | - | -0.021 | -63 [-1,130 to 1,094] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 67 | 9.0 % [4-18] | 20.9 % | 43.5 % | no / no | 9.7 % | no / no | -0.070 [-0.239 to +0.109] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 67 | 11.9 % [6-22] | 25.4 % | - | - | - | - | -0.049 | -208 [-1,201 to 832] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 67 | 9.0 % [4-18] | 20.9 % | 43.5 % | no / no | 9.7 % | no / no | -0.167 [-0.337 to +0.009] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 67 | 11.9 % [6-22] | 25.4 % | - | - | - | - | -0.156 | -779 [-1,760 to 208] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 66 | 9.1 % [4-18] | 21.2 % | 43.5 % | no / no | 9.9 % | no / no | -0.064 [-0.235 to +0.113] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 66 | 12.1 % [6-22] | 25.8 % | - | - | - | - | -0.043 | -173 [-1,170 to 854] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 67 | 34.3 % [24-46] | 17.9 % | 61.1 % | no / no | 35.8 % | no / no | -0.065 [-0.210 to +0.081] | - |
| X5 A2 + D4 | MODELLED premium | 67 | 32.8 % [23-45] | 22.4 % | - | - | - | - | -0.060 | -284 [-1,181 to 609] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 66 | 9.1 % [4-18] | 21.2 % | 43.5 % | no / no | 9.9 % | no / no | -0.163 [-0.335 to +0.015] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 66 | 12.1 % [6-22] | 25.8 % | - | - | - | - | -0.152 | -753 [-1,749 to 234] |

### D-19 three measures - MIDCPNIFTY_PRE_2024-11-20 - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 19 | 68.4 % [46-85] | 10.5 % | 78.9 % | no / no | 67.0 % | yes / no | -0.085 [-0.333 to +0.170] | - |
| B0 baseline (live rules) | MODELLED premium | 19 | 52.6 % [32-73] | 26.3 % | - | - | - | - | +0.127 | 532 [-1,564 to 2,705] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 19 | 68.4 % [46-85] | 10.5 % | 78.9 % | no / no | 67.0 % | yes / no | -0.085 [-0.333 to +0.170] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 19 | 52.6 % [32-73] | 26.3 % | - | - | - | - | +0.070 | 214 [-1,984 to 2,513] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 19 | 68.4 % [46-85] | 10.5 % | 78.9 % | no / no | 67.0 % | yes / no | -0.181 [-0.490 to +0.163] | - |
| D2 hold for T3, static stop | MODELLED premium | 19 | 52.6 % [32-73] | 26.3 % | - | - | - | - | +0.007 | -196 [-2,641 to 2,549] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 19 | 68.4 % [46-85] | 10.5 % | 78.9 % | no / no | 67.0 % | yes / no | -0.083 [-0.301 to +0.110] | - |
| D3 exit all at T1, static stop | MODELLED premium | 19 | 52.6 % [32-73] | 26.3 % | - | - | - | - | +0.077 | 332 [-1,641 to 2,186] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 19 | 68.4 % [46-85] | 10.5 % | 78.9 % | no / no | 67.0 % | yes / no | -0.087 [-0.313 to +0.126] | - |
| D4 book half at T1, rest live | MODELLED premium | 19 | 52.6 % [32-73] | 26.3 % | - | - | - | - | +0.123 | 551 [-1,365 to 2,424] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 19 | 47.4 % [27-68] | 31.6 % | 61.1 % | no / no | 44.0 % | yes / no | -0.090 [-0.425 to +0.256] | - |
| A1 re-price at activation | MODELLED premium | 19 | 47.4 % [27-68] | 26.3 % | - | - | - | - | +0.113 | 580 [-1,598 to 2,853] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 19 | 47.4 % [27-68] | 31.6 % | 61.1 % | no / no | 44.0 % | yes / no | -0.090 [-0.425 to +0.256] | - |
| A2 re-price at activation + theta | MODELLED premium | 18 | 55.6 % [34-75] | 22.2 % | - | - | - | - | +0.170 | 892 [-1,331 to 2,973] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 19 | 57.9 % [36-77] | 31.6 % | 66.2 % | no / no | 53.5 % | yes / no | -0.084 [-0.415 to +0.261] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 19 | 57.9 % [36-77] | 26.3 % | - | - | - | - | +0.090 | 464 [-1,668 to 2,623] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 19 | 57.9 % [36-77] | 31.6 % | 66.2 % | no / no | 53.5 % | yes / no | -0.084 [-0.415 to +0.261] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 18 | 72.2 % [49-88] | 16.7 % | - | - | - | - | +0.193 | 1,036 [-1,113 to 2,966] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 19 | 10.5 % [3-31] | 21.1 % | 43.5 % | no / no | 9.5 % | yes / no | -0.102 [-0.386 to +0.201] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 19 | 31.6 % [15-54] | 31.6 % | - | - | - | - | +0.159 | 699 [-1,545 to 3,216] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 19 | 68.4 % [46-85] | 10.5 % | 78.9 % | no / no | 67.0 % | yes / no | -0.085 [-0.333 to +0.170] | - |
| E1 no activation after 14:45 | MODELLED premium | 19 | 52.6 % [32-73] | 26.3 % | - | - | - | - | +0.127 | 532 [-1,564 to 2,705] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 16 | 62.5 % [39-82] | 12.5 % | 78.3 % | no / no | 68.0 % | no / no | -0.147 [-0.420 to +0.133] | - |
| E2 no activation after 12:30 | MODELLED premium | 16 | 50.0 % [28-72] | 31.2 % | - | - | - | - | +0.033 | 29 [-2,358 to 2,532] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 19 | 10.5 % [3-31] | 42.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.115 [-0.460 to +0.246] | - |
| X1 A2 + C2 | MODELLED premium | 18 | 16.7 % [6-39] | 27.8 % | - | - | - | - | +0.144 | 715 [-1,467 to 2,748] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 19 | 10.5 % [3-31] | 42.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.122 [-0.464 to +0.233] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 18 | 16.7 % [6-39] | 27.8 % | - | - | - | - | +0.145 | 776 [-1,377 to 2,639] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 19 | 10.5 % [3-31] | 42.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.241 [-0.599 to +0.146] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 18 | 16.7 % [6-39] | 27.8 % | - | - | - | - | +0.057 | 275 [-2,090 to 2,412] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 19 | 10.5 % [3-31] | 42.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.122 [-0.464 to +0.233] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 18 | 16.7 % [6-39] | 27.8 % | - | - | - | - | +0.145 | 776 [-1,377 to 2,639] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 19 | 47.4 % [27-68] | 31.6 % | 61.1 % | no / no | 44.0 % | yes / no | -0.086 [-0.405 to +0.233] | - |
| X5 A2 + D4 | MODELLED premium | 18 | 55.6 % [34-75] | 22.2 % | - | - | - | - | +0.150 | 830 [-1,197 to 2,598] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 19 | 10.5 % [3-31] | 42.1 % | 43.5 % | no / no | 15.8 % | no / no | -0.241 [-0.599 to +0.146] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 18 | 16.7 % [6-39] | 27.8 % | - | - | - | - | +0.057 | 275 [-2,090 to 2,412] |

### D-19 three measures - MIDCPNIFTY_PRE_2024-11-20 - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |

### D-19 three measures - NIFTY - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.071 [-0.163 to +0.014] | - |
| B0 baseline (live rules) | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | +0.062 | 247 [-214 to 731] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.080 [-0.172 to +0.006] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | +0.059 | 203 [-276 to 690] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.070 [-0.170 to +0.035] | - |
| D2 hold for T3, static stop | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | +0.076 | 260 [-257 to 804] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.150 [-0.222 to -0.084] | - |
| D3 exit all at T1, static stop | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | -0.029 | -96 [-442 to 249] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 209 | 57.4 % [51-64] | 17.2 % | 74.9 % | no / no | 60.9 % | no / no | -0.109 [-0.187 to -0.038] | - |
| D4 book half at T1, rest live | MODELLED premium | 209 | 44.0 % [38-51] | 26.3 % | - | - | - | - | +0.021 | 99 [-280 to 491] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 209 | 42.6 % [36-49] | 24.9 % | 61.1 % | no / no | 43.7 % | no / no | -0.090 [-0.194 to +0.021] | - |
| A1 re-price at activation | MODELLED premium | 208 | 42.8 % [36-50] | 26.0 % | - | - | - | - | +0.050 | 211 [-255 to 707] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 209 | 42.6 % [36-49] | 24.9 % | 61.1 % | no / no | 43.7 % | no / no | -0.090 [-0.194 to +0.021] | - |
| A2 re-price at activation + theta | MODELLED premium | 185 | 48.6 % [42-56] | 24.9 % | - | - | - | - | +0.024 | 98 [-402 to 647] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 209 | 49.8 % [43-56] | 24.9 % | 66.5 % | no / no | 53.4 % | no / no | -0.106 [-0.206 to -0.003] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 208 | 49.5 % [43-56] | 25.5 % | - | - | - | - | +0.036 | 156 [-297 to 635] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 209 | 49.8 % [43-56] | 24.9 % | 66.5 % | no / no | 53.4 % | no / no | -0.106 [-0.206 to -0.003] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 173 | 54.3 % [47-62] | 25.4 % | - | - | - | - | +0.018 | 59 [-432 to 538] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 209 | 14.4 % [10-20] | 22.5 % | 43.7 % | no / no | 11.7 % | yes / no | -0.072 [-0.175 to +0.031] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 209 | 27.8 % [22-34] | 29.2 % | - | - | - | - | +0.088 | 323 [-197 to 876] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 206 | 57.8 % [51-64] | 17.5 % | 74.9 % | no / no | 61.4 % | no / no | -0.070 [-0.155 to +0.020] | - |
| E1 no activation after 14:45 | MODELLED premium | 206 | 44.7 % [38-52] | 26.7 % | - | - | - | - | +0.065 | 254 [-220 to 727] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 163 | 63.8 % [56-71] | 20.2 % | 74.6 % | no / no | 64.9 % | no / no | -0.035 [-0.142 to +0.068] | - |
| E2 no activation after 12:30 | MODELLED premium | 163 | 49.1 % [42-57] | 29.4 % | - | - | - | - | +0.124 | 439 [-119 to 1,018] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 209 | 19.6 % [15-26] | 27.8 % | 43.5 % | no / no | 16.7 % | yes / no | -0.091 [-0.203 to +0.028] | - |
| X1 A2 + C2 | MODELLED premium | 185 | 28.6 % [23-36] | 28.1 % | - | - | - | - | +0.095 | 347 [-247 to 991] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 209 | 19.6 % [15-26] | 27.8 % | 43.5 % | no / no | 16.7 % | yes / no | -0.095 [-0.202 to +0.015] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 185 | 28.6 % [23-36] | 28.1 % | - | - | - | - | +0.056 | 207 [-299 to 740] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 209 | 19.6 % [15-26] | 27.8 % | 43.5 % | no / no | 16.7 % | yes / no | -0.086 [-0.194 to +0.028] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 185 | 28.6 % [23-36] | 28.1 % | - | - | - | - | +0.048 | 182 [-319 to 708] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 206 | 19.9 % [15-26] | 28.2 % | 43.5 % | no / no | 16.9 % | yes / no | -0.094 [-0.201 to +0.014] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 183 | 29.0 % [23-36] | 28.4 % | - | - | - | - | +0.059 | 218 [-287 to 726] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 209 | 42.6 % [36-49] | 24.9 % | 61.1 % | no / no | 43.7 % | no / no | -0.119 [-0.214 to -0.026] | - |
| X5 A2 + D4 | MODELLED premium | 185 | 48.6 % [42-56] | 24.9 % | - | - | - | - | -0.002 | 2 [-427 to 440] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 206 | 19.9 % [15-26] | 28.2 % | 43.5 % | no / no | 16.9 % | yes / no | -0.084 [-0.198 to +0.030] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 183 | 29.0 % [23-36] | 28.4 % | - | - | - | - | +0.052 | 193 [-324 to 700] |

### D-19 three measures - NIFTY - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |
| B0 baseline (live rules) | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.144 [-0.285 to +0.001] | - |
| B0 baseline (live rules) | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.041 | -327 [-1,103 to 526] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.144 [-0.285 to +0.001] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.045 | -364 [-1,135 to 508] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.120 | 3,284 [101 to 6,467] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.109 [-0.258 to +0.046] | - |
| D2 hold for T3, static stop | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.035 | -365 [-1,141 to 524] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.218 [+0.192 to +0.244] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +0.658 | 2,051 [1,949 to 2,154] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.139 [-0.263 to -0.027] | - |
| D3 exit all at T1, static stop | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.077 | -478 [-1,119 to 191] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.444 [+0.266 to +0.621] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +0.868 | 2,596 [971 to 4,220] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 69 | 46.4 % [35-58] | 13.0 % | 72.3 % | no / no | 51.9 % | no / no | -0.143 [-0.268 to -0.021] | - |
| D4 book half at T1, rest live | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.058 | -387 [-1,070 to 316] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 61.1 % | yes / no | 48.7 % | yes / no | +0.975 [+0.358 to +1.591] | - |
| A1 re-price at activation | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.054 | 3,278 [-235 to 6,790] |
| A1 re-price at activation | underlying (MODELLED set) | 69 | 31.9 % [22-44] | 23.2 % | 61.1 % | no / no | 37.1 % | no / no | -0.133 [-0.306 to +0.054] | - |
| A1 re-price at activation | MODELLED premium | 69 | 30.4 % [21-42] | 26.1 % | - | - | - | - | -0.044 | -313 [-1,113 to 569] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 61.1 % | yes / no | 48.7 % | yes / no | +0.975 [+0.358 to +1.591] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.054 | 3,278 [-235 to 6,790] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 69 | 31.9 % [22-44] | 23.2 % | 61.1 % | no / no | 37.1 % | no / no | -0.133 [-0.306 to +0.054] | - |
| A2 re-price at activation + theta | MODELLED premium | 63 | 34.9 % [24-47] | 23.8 % | - | - | - | - | -0.064 | -393 [-1,169 to 405] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 64.0 % | yes / no | 53.3 % | yes / no | +0.878 [+0.358 to +1.398] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +0.899 | 2,794 [-235 to 5,822] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 69 | 43.5 % [32-55] | 23.2 % | 66.1 % | no / no | 46.8 % | no / no | -0.187 [-0.340 to -0.027] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 69 | 33.3 % [23-45] | 26.1 % | - | - | - | - | -0.090 | -515 [-1,216 to 256] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 64.0 % | yes / no | 53.3 % | yes / no | +0.878 [+0.358 to +1.398] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +0.416 | 1,286 [-235 to 2,807] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 69 | 43.5 % [32-55] | 23.2 % | 66.1 % | no / no | 46.8 % | no / no | -0.187 [-0.340 to -0.027] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 60 | 40.0 % [29-53] | 23.3 % | - | - | - | - | -0.125 | -652 [-1,380 to 69] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 13.6 % | yes / no | +1.016 [+0.298 to +1.734] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +0.391 | 1,102 [-748 to 2,952] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 69 | 8.7 % [4-18] | 13.0 % | 43.5 % | no / no | 6.1 % | yes / no | -0.066 [-0.233 to +0.121] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 69 | 10.1 % [5-20] | 26.1 % | - | - | - | - | +0.032 | -61 [-971 to 999] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 67 | 46.3 % [35-58] | 13.4 % | 72.2 % | no / no | 52.7 % | no / no | -0.143 [-0.289 to +0.003] | - |
| E1 no activation after 14:45 | MODELLED premium | 67 | 31.3 % [22-43] | 26.9 % | - | - | - | - | -0.043 | -332 [-1,108 to 528] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 75.3 % | yes / no | 65.4 % | yes / no | +0.678 [+0.298 to +1.059] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +1.070 | 3,116 [-235 to 6,467] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 57 | 47.4 % [35-60] | 14.0 % | 72.4 % | no / no | 55.0 % | no / no | -0.187 [-0.340 to -0.038] | - |
| E2 no activation after 12:30 | MODELLED premium | 57 | 29.8 % [20-43] | 29.8 % | - | - | - | - | -0.130 | -716 [-1,512 to 120] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 20.4 % | yes / no | +1.270 [+0.358 to +2.182] | - |
| X1 A2 + C2 | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +1.086 | 3,349 [-845 to 7,542] |
| X1 A2 + C2 | underlying (MODELLED set) | 69 | 8.7 % [4-18] | 23.2 % | 43.5 % | no / no | 9.9 % | no / no | -0.096 [-0.292 to +0.137] | - |
| X1 A2 + C2 | MODELLED premium | 63 | 11.1 % [6-21] | 23.8 % | - | - | - | - | +0.065 | 127 [-859 to 1,188] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 20.4 % | yes / no | +1.013 [+0.358 to +1.667] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +0.792 | 2,431 [-845 to 5,706] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 69 | 8.7 % [4-18] | 23.2 % | 43.5 % | no / no | 9.9 % | no / no | -0.137 [-0.313 to +0.058] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 63 | 11.1 % [6-21] | 23.8 % | - | - | - | - | -0.005 | -138 [-970 to 742] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 20.4 % | yes / no | +0.761 [+0.358 to +1.164] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +0.631 | 1,974 [101 to 3,846] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 69 | 8.7 % [4-18] | 23.2 % | 43.5 % | no / no | 9.9 % | no / no | -0.178 [-0.338 to -0.007] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 63 | 11.1 % [6-21] | 23.8 % | - | - | - | - | -0.088 | -531 [-1,266 to 223] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 20.4 % | yes / no | +1.013 [+0.358 to +1.667] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +0.792 | 2,431 [-845 to 5,706] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 67 | 9.0 % [4-18] | 23.9 % | 43.5 % | no / no | 10.2 % | no / no | -0.138 [-0.316 to +0.058] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 61 | 11.5 % [6-22] | 24.6 % | - | - | - | - | -0.007 | -138 [-1,021 to 793] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 2 | 100.0 % [34-100] | 0.0 % | 61.1 % | yes / no | 48.7 % | yes / no | +0.731 [+0.423 to +1.040] | - |
| X5 A2 + D4 | REAL_OPTION premium | 2 | 100.0 % [34-100] | 0.0 % | - | - | - | - | +0.843 | 2,676 [971 to 4,381] |
| X5 A2 + D4 | underlying (MODELLED set) | 69 | 31.9 % [22-44] | 23.2 % | 61.1 % | no / no | 37.1 % | no / no | -0.143 [-0.302 to +0.016] | - |
| X5 A2 + D4 | MODELLED premium | 63 | 34.9 % [24-47] | 23.8 % | - | - | - | - | -0.070 | -406 [-1,088 to 286] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 2 | 50.0 % [10-90] | 0.0 % | 43.5 % | yes / no | 20.4 % | yes / no | +0.761 [+0.358 to +1.164] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 2 | 50.0 % [10-90] | 0.0 % | - | - | - | - | +0.631 | 1,974 [101 to 3,846] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 67 | 9.0 % [4-18] | 23.9 % | 43.5 % | no / no | 10.2 % | no / no | -0.180 [-0.350 to -0.007] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 61 | 11.5 % [6-22] | 24.6 % | - | - | - | - | -0.092 | -544 [-1,317 to 248] |

### D-19 three measures - NIFTY_PRE_2024-11-20 - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 70.1 % | no / no | 59.2 % | yes / no | -0.058 [-0.391 to +0.319] | - |
| B0 baseline (live rules) | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.201 | 704 [-875 to 2,500] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 70.1 % | no / no | 59.2 % | yes / no | -0.058 [-0.391 to +0.319] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.272 | 1,010 [-868 to 3,208] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 70.1 % | no / no | 59.2 % | yes / no | -0.099 [-0.549 to +0.422] | - |
| D2 hold for T3, static stop | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.155 | 534 [-1,504 to 2,986] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 70.1 % | no / no | 59.2 % | yes / no | -0.097 [-0.359 to +0.160] | - |
| D3 exit all at T1, static stop | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.080 | 361 [-921 to 1,566] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 70.1 % | no / no | 59.2 % | yes / no | -0.080 [-0.369 to +0.224] | - |
| D4 book half at T1, rest live | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.139 | 511 [-797 to 1,892] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 17 | 47.1 % [26-69] | 29.4 % | 61.1 % | no / no | 48.4 % | no / no | +0.063 [-0.324 to +0.502] | - |
| A1 re-price at activation | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.303 | 1,214 [-541 to 3,296] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 17 | 47.1 % [26-69] | 29.4 % | 61.1 % | no / no | 48.4 % | no / no | +0.063 [-0.324 to +0.502] | - |
| A2 re-price at activation + theta | MODELLED premium | 16 | 50.0 % [28-72] | 31.2 % | - | - | - | - | +0.312 | 1,265 [-616 to 3,539] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 65.0 % | no / no | 54.6 % | yes / no | -0.001 [-0.343 to +0.375] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.198 | 843 [-814 to 2,812] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 65.0 % | no / no | 54.6 % | yes / no | -0.001 [-0.343 to +0.375] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 16 | 56.2 % [33-77] | 25.0 % | - | - | - | - | +0.168 | 722 [-916 to 2,784] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 17 | 17.6 % [6-41] | 41.2 % | 43.5 % | no / no | 14.3 % | yes / no | -0.032 [-0.380 to +0.357] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 17 | 29.4 % [13-53] | 41.2 % | - | - | - | - | +0.125 | 445 [-1,034 to 2,125] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 17 | 64.7 % [41-83] | 23.5 % | 70.1 % | no / no | 59.2 % | yes / no | -0.058 [-0.391 to +0.319] | - |
| E1 no activation after 14:45 | MODELLED premium | 17 | 52.9 % [31-74] | 29.4 % | - | - | - | - | +0.201 | 704 [-875 to 2,500] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 14 | 57.1 % [33-79] | 28.6 % | 69.8 % | no / no | 58.1 % | no / no | -0.081 [-0.479 to +0.336] | - |
| E2 no activation after 12:30 | MODELLED premium | 14 | 42.9 % [21-67] | 35.7 % | - | - | - | - | +0.026 | 74 [-1,472 to 1,876] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 17 | 23.5 % [10-47] | 41.2 % | 43.5 % | no / no | 19.4 % | yes / no | -0.016 [-0.380 to +0.386] | - |
| X1 A2 + C2 | MODELLED premium | 16 | 31.2 % [14-56] | 43.8 % | - | - | - | - | +0.229 | 958 [-728 to 2,968] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 17 | 23.5 % [10-47] | 41.2 % | 43.5 % | no / no | 19.4 % | yes / no | -0.020 [-0.380 to +0.385] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 16 | 31.2 % [14-56] | 43.8 % | - | - | - | - | +0.207 | 878 [-715 to 2,767] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 17 | 23.5 % [10-47] | 41.2 % | 43.5 % | no / no | 19.4 % | yes / no | -0.107 [-0.554 to +0.394] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 16 | 31.2 % [14-56] | 43.8 % | - | - | - | - | -0.007 | 28 [-1,756 to 2,159] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 17 | 23.5 % [10-47] | 41.2 % | 43.5 % | no / no | 19.4 % | yes / no | -0.020 [-0.380 to +0.385] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 16 | 31.2 % [14-56] | 43.8 % | - | - | - | - | +0.207 | 878 [-715 to 2,767] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 17 | 47.1 % [26-69] | 29.4 % | 61.1 % | no / no | 48.4 % | no / no | +0.022 [-0.309 to +0.373] | - |
| X5 A2 + D4 | MODELLED premium | 16 | 50.0 % [28-72] | 31.2 % | - | - | - | - | +0.193 | 820 [-697 to 2,494] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 17 | 23.5 % [10-47] | 41.2 % | 43.5 % | no / no | 19.4 % | yes / no | -0.107 [-0.554 to +0.394] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 16 | 31.2 % [14-56] | 43.8 % | - | - | - | - | -0.007 | 28 [-1,756 to 2,159] |

### D-19 three measures - NIFTY_PRE_2024-11-20 - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B0 baseline (live rules) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D2 hold for T3, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D3 exit all at T1, static stop | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| D4 book half at T1, rest live | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A1 re-price at activation | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| A2 re-price at activation + theta | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E1 no activation after 14:45 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| E2 no activation after 12:30 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X1 A2 + C2 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X2 A2 + C2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X3 A2 + C2 + D3 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X5 A2 + D4 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 0 | - | - | - | - | - | - | - | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 0 | - | - | - | - | - | - | - | - |

### D-19 three measures - STOCK_CE - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.265 [-0.413 to -0.109] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.195 | -755 [-1,503 to 398] |
| B0 baseline (live rules) | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.080 [-0.103 to -0.058] | - |
| B0 baseline (live rules) | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.016 | -57 [-176 to 58] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.249 [-0.406 to -0.100] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.194 | -740 [-1,525 to 370] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.081 [-0.105 to -0.059] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.013 | -49 [-182 to 78] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.320 [-0.534 to -0.138] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.269 | -1,030 [-1,967 to 202] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.077 [-0.109 to -0.048] | - |
| D2 hold for T3, static stop | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.005 | -29 [-180 to 117] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.197 [-0.326 to -0.086] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.145 | -578 [-1,229 to 163] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.102 [-0.120 to -0.086] | - |
| D3 exit all at T1, static stop | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.043 | -152 [-254 to -55] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 108 | 50.0 % [41-59] | 18.5 % | 72.4 % | no / no | 57.8 % | no / no | -0.246 [-0.377 to -0.110] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.165 | -651 [-1,331 to 263] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 19049 | 55.3 % [55-56] | 12.7 % | 73.0 % | no / no | 57.8 % | no / no | -0.093 [-0.113 to -0.075] | - |
| D4 book half at T1, rest live | MODELLED premium | 19532 | 41.2 % [40-42] | 19.0 % | - | - | - | - | -0.028 | -100 [-206 to 0] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 108 | 35.2 % [27-45] | 25.9 % | 61.1 % | no / no | 42.4 % | no / no | -0.329 [-0.515 to -0.121] | - |
| A1 re-price at activation | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.208 | -813 [-1,602 to 378] |
| A1 re-price at activation | underlying (MODELLED set) | 19051 | 40.5 % [40-41] | 19.4 % | 61.1 % | no / no | 42.6 % | no / no | -0.089 [-0.120 to -0.061] | - |
| A1 re-price at activation | MODELLED premium | 19531 | 40.3 % [40-41] | 18.6 % | - | - | - | - | -0.015 | -57 [-180 to 64] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 108 | 35.2 % [27-45] | 25.9 % | 61.1 % | no / no | 42.4 % | no / no | -0.329 [-0.515 to -0.121] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.208 | -813 [-1,602 to 378] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 19051 | 40.5 % [40-41] | 19.4 % | 61.1 % | no / no | 42.6 % | no / no | -0.089 [-0.120 to -0.061] | - |
| A2 re-price at activation + theta | MODELLED premium | 19531 | 41.0 % [40-42] | 18.5 % | - | - | - | - | -0.016 | -59 [-181 to 60] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 108 | 48.1 % [39-57] | 25.9 % | 68.3 % | no / no | 56.0 % | no / no | -0.323 [-0.478 to -0.151] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 108 | 44.4 % [35-54] | 18.5 % | - | - | - | - | -0.202 | -751 [-1,457 to 404] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 19051 | 51.3 % [51-52] | 18.5 % | 67.5 % | no / no | 53.9 % | no / no | -0.093 [-0.123 to -0.066] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 19300 | 51.4 % [51-52] | 17.8 % | - | - | - | - | -0.019 | -69 [-182 to 43] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 108 | 48.1 % [39-57] | 25.9 % | 68.3 % | no / no | 56.0 % | no / no | -0.323 [-0.478 to -0.151] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 108 | 44.4 % [35-54] | 18.5 % | - | - | - | - | -0.202 | -751 [-1,457 to 404] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 19051 | 51.3 % [51-52] | 18.5 % | 67.5 % | no / no | 53.9 % | no / no | -0.093 [-0.123 to -0.066] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 19300 | 52.2 % [52-53] | 17.7 % | - | - | - | - | -0.019 | -68 [-180 to 43] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 17 | 41.2 % [22-64] | 52.9 % | 40.0 % | yes / no | 35.9 % | yes / no | -0.177 [-0.515 to +0.181] | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 108 | 14.8 % [9-23] | 25.9 % | 48.7 % | no / no | 19.9 % | no / no | -0.307 [-0.481 to -0.139] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 111 | 12.6 % [8-20] | 24.3 % | - | - | - | - | -0.203 | -803 [-1,568 to 257] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 19049 | 13.7 % [13-14] | 16.0 % | 44.6 % | no / no | 13.4 % | yes / no | -0.071 [-0.101 to -0.044] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 19532 | 20.9 % [20-22] | 21.5 % | - | - | - | - | -0.009 | -38 [-170 to 89] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 100 | 53.0 % [43-62] | 20.0 % | 72.5 % | no / no | 59.6 % | no / no | -0.268 [-0.413 to -0.091] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 100 | 41.0 % [32-51] | 20.0 % | - | - | - | - | -0.185 | -719 [-1,521 to 585] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 18212 | 57.1 % [56-58] | 13.2 % | 73.3 % | no / no | 59.8 % | no / no | -0.079 [-0.104 to -0.055] | - |
| E1 no activation after 14:45 | MODELLED premium | 18214 | 43.7 % [43-44] | 20.3 % | - | - | - | - | -0.011 | -45 [-171 to 83] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 73 | 54.8 % [43-66] | 26.0 % | 72.6 % | no / no | 63.9 % | no / no | -0.363 [-0.529 to -0.232] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 73 | 41.1 % [30-53] | 23.3 % | - | - | - | - | -0.272 | -1,123 [-1,945 to -68] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 14054 | 61.4 % [61-62] | 15.7 % | 73.5 % | no / no | 64.2 % | no / no | -0.080 [-0.108 to -0.052] | - |
| E2 no activation after 12:30 | MODELLED premium | 14054 | 48.3 % [48-49] | 23.9 % | - | - | - | - | -0.001 | -8 [-158 to 141] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 108 | 7.4 % [4-14] | 30.6 % | 43.4 % | no / no | 14.8 % | no / no | -0.355 [-0.530 to -0.156] | - |
| X1 A2 + C2 | REAL_OPTION premium | 111 | 9.9 % [6-17] | 24.3 % | - | - | - | - | -0.223 | -879 [-1,678 to 233] |
| X1 A2 + C2 | underlying (MODELLED set) | 19051 | 15.9 % [15-16] | 21.7 % | 43.5 % | no / no | 16.0 % | no / no | -0.085 [-0.118 to -0.053] | - |
| X1 A2 + C2 | MODELLED premium | 19531 | 20.3 % [20-21] | 20.8 % | - | - | - | - | -0.010 | -40 [-175 to 88] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 108 | 7.4 % [4-14] | 30.6 % | 43.4 % | no / no | 14.8 % | no / no | -0.348 [-0.529 to -0.138] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 111 | 9.9 % [6-17] | 24.3 % | - | - | - | - | -0.220 | -866 [-1,669 to 248] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 19051 | 15.9 % [15-16] | 21.7 % | 43.5 % | no / no | 16.0 % | no / no | -0.089 [-0.120 to -0.059] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 19531 | 20.3 % [20-21] | 20.8 % | - | - | - | - | -0.017 | -61 [-186 to 60] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 108 | 7.4 % [4-14] | 30.6 % | 43.4 % | no / no | 14.8 % | no / no | -0.363 [-0.567 to -0.153] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 111 | 9.9 % [6-17] | 24.3 % | - | - | - | - | -0.259 | -1,046 [-1,992 to 214] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 19051 | 15.9 % [15-16] | 21.7 % | 43.5 % | no / no | 16.0 % | no / no | -0.093 [-0.127 to -0.060] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 19531 | 20.3 % [20-21] | 20.8 % | - | - | - | - | -0.021 | -79 [-214 to 54] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 100 | 8.0 % [4-15] | 33.0 % | 43.4 % | no / no | 15.8 % | no / no | -0.343 [-0.533 to -0.126] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 100 | 11.0 % [6-19] | 27.0 % | - | - | - | - | -0.214 | -841 [-1,675 to 440] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 18214 | 16.5 % [16-17] | 22.6 % | 43.5 % | no / no | 16.6 % | no / no | -0.088 [-0.122 to -0.055] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 18214 | 21.5 % [21-22] | 22.2 % | - | - | - | - | -0.012 | -49 [-181 to 84] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 108 | 35.2 % [27-45] | 25.9 % | 61.1 % | no / no | 42.4 % | no / no | -0.307 [-0.469 to -0.126] | - |
| X5 A2 + D4 | REAL_OPTION premium | 111 | 36.9 % [28-46] | 18.0 % | - | - | - | - | -0.175 | -697 [-1,432 to 275] |
| X5 A2 + D4 | underlying (MODELLED set) | 19051 | 40.5 % [40-41] | 19.4 % | 61.1 % | no / no | 42.6 % | no / no | -0.101 [-0.128 to -0.076] | - |
| X5 A2 + D4 | MODELLED premium | 19531 | 41.0 % [40-42] | 18.5 % | - | - | - | - | -0.028 | -99 [-208 to 5] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 100 | 8.0 % [4-15] | 33.0 % | 43.4 % | no / no | 15.8 % | no / no | -0.359 [-0.572 to -0.130] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 100 | 11.0 % [6-19] | 27.0 % | - | - | - | - | -0.258 | -1,041 [-2,070 to 419] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 18214 | 16.5 % [16-17] | 22.6 % | 43.5 % | no / no | 16.6 % | no / no | -0.093 [-0.128 to -0.057] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 18214 | 21.5 % [21-22] | 22.2 % | - | - | - | - | -0.017 | -69 [-215 to 76] |

### D-19 three measures - STOCK_CE - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.037 [-0.460 to +0.239] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.052 | -208 [-1,614 to 896] |
| B0 baseline (live rules) | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.099 [-0.134 to -0.063] | - |
| B0 baseline (live rules) | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.049 | -184 [-355 to -8] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.050 [-0.479 to +0.223] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.072 | -270 [-1,767 to 797] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.099 [-0.135 to -0.062] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.048 | -178 [-366 to 13] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.057 [-0.540 to +0.259] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.072 | -309 [-2,057 to 1,164] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.108 [-0.155 to -0.062] | - |
| D2 hold for T3, static stop | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.046 | -168 [-386 to 57] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.124 [-0.453 to +0.058] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.083 | -255 [-1,400 to 422] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.120 [-0.149 to -0.093] | - |
| D3 exit all at T1, static stop | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.075 | -270 [-415 to -137] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 166 | 59.0 % [51-66] | 21.7 % | 70.4 % | no / no | 59.6 % | no / no | -0.081 [-0.445 to +0.144] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 166 | 45.8 % [38-53] | 24.7 % | - | - | - | - | -0.062 | -222 [-1,454 to 647] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 6200 | 52.8 % [52-54] | 13.3 % | 72.1 % | no / no | 56.6 % | no / no | -0.113 [-0.144 to -0.082] | - |
| D4 book half at T1, rest live | MODELLED premium | 6340 | 39.9 % [39-41] | 19.9 % | - | - | - | - | -0.061 | -222 [-374 to -73] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 166 | 44.0 % [37-52] | 26.5 % | 61.1 % | no / no | 47.5 % | no / no | -0.075 [-0.624 to +0.251] | - |
| A1 re-price at activation | REAL_OPTION premium | 166 | 44.6 % [37-52] | 25.3 % | - | - | - | - | -0.055 | -218 [-1,625 to 875] |
| A1 re-price at activation | underlying (MODELLED set) | 6201 | 39.4 % [38-41] | 19.6 % | 61.1 % | no / no | 42.4 % | no / no | -0.117 [-0.162 to -0.074] | - |
| A1 re-price at activation | MODELLED premium | 6340 | 39.2 % [38-40] | 19.2 % | - | - | - | - | -0.047 | -174 [-352 to 8] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 166 | 44.0 % [37-52] | 26.5 % | 61.1 % | no / no | 47.5 % | no / no | -0.075 [-0.624 to +0.251] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 166 | 46.4 % [39-54] | 24.7 % | - | - | - | - | -0.052 | -215 [-1,632 to 883] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 6201 | 39.4 % [38-41] | 19.6 % | 61.1 % | no / no | 42.4 % | no / no | -0.117 [-0.162 to -0.074] | - |
| A2 re-price at activation + theta | MODELLED premium | 6340 | 39.8 % [39-41] | 19.1 % | - | - | - | - | -0.047 | -171 [-349 to 10] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 166 | 54.8 % [47-62] | 26.5 % | 66.4 % | no / no | 56.9 % | no / no | -0.109 [-0.604 to +0.193] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 166 | 54.8 % [47-62] | 24.7 % | - | - | - | - | -0.079 | -347 [-1,617 to 590] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 6201 | 49.5 % [48-51] | 19.0 % | 67.4 % | no / no | 53.7 % | no / no | -0.123 [-0.163 to -0.084] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 6262 | 49.4 % [48-51] | 18.9 % | - | - | - | - | -0.056 | -211 [-373 to -48] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 166 | 54.8 % [47-62] | 26.5 % | 66.4 % | no / no | 56.9 % | no / no | -0.109 [-0.604 to +0.193] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 166 | 54.8 % [47-62] | 24.7 % | - | - | - | - | -0.082 | -359 [-1,624 to 571] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 6201 | 49.5 % [48-51] | 19.0 % | 67.4 % | no / no | 53.7 % | no / no | -0.123 [-0.163 to -0.084] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 6261 | 50.1 % [49-51] | 18.8 % | - | - | - | - | -0.056 | -212 [-376 to -48] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 6 | 50.0 % [19-81] | 50.0 % | 34.8 % | yes / no | 33.1 % | yes / no | +0.697 [-1.101 to +3.031] | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 166 | 19.9 % [14-27] | 26.5 % | 44.8 % | no / no | 18.9 % | yes / no | -0.028 [-0.555 to +0.323] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 166 | 21.1 % [16-28] | 29.5 % | - | - | - | - | +0.003 | -79 [-1,674 to 1,168] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 6200 | 14.0 % [13-15] | 16.4 % | 44.6 % | no / no | 13.4 % | yes / no | -0.108 [-0.152 to -0.062] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 6340 | 20.1 % [19-21] | 22.1 % | - | - | - | - | -0.048 | -162 [-361 to 47] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 163 | 58.9 % [51-66] | 22.1 % | 70.3 % | no / no | 60.1 % | no / no | -0.048 [-0.460 to +0.227] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 163 | 46.6 % [39-54] | 25.2 % | - | - | - | - | -0.054 | -216 [-1,614 to 922] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 5935 | 54.4 % [53-56] | 13.8 % | 72.3 % | no / no | 58.4 % | no / no | -0.100 [-0.137 to -0.061] | - |
| E1 no activation after 14:45 | MODELLED premium | 5936 | 42.3 % [41-44] | 21.2 % | - | - | - | - | -0.046 | -173 [-358 to 23] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 128 | 61.7 % [53-70] | 26.6 % | 69.4 % | no / no | 63.2 % | no / no | -0.062 [-0.469 to +0.242] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 128 | 48.4 % [40-57] | 29.7 % | - | - | - | - | -0.091 | -493 [-1,812 to 737] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 4621 | 57.9 % [56-59] | 16.2 % | 72.4 % | no / no | 62.4 % | no / no | -0.109 [-0.149 to -0.074] | - |
| E2 no activation after 12:30 | MODELLED premium | 4621 | 45.9 % [44-47] | 24.8 % | - | - | - | - | -0.057 | -216 [-399 to -42] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 166 | 19.9 % [14-27] | 28.9 % | 43.5 % | no / no | 20.1 % | no / no | -0.004 [-0.636 to +0.404] | - |
| X1 A2 + C2 | REAL_OPTION premium | 166 | 20.5 % [15-27] | 29.5 % | - | - | - | - | -0.007 | -111 [-1,719 to 1,157] |
| X1 A2 + C2 | underlying (MODELLED set) | 6201 | 15.6 % [15-17] | 21.7 % | 43.5 % | no / no | 15.7 % | no / no | -0.119 [-0.168 to -0.068] | - |
| X1 A2 + C2 | MODELLED premium | 6340 | 19.7 % [19-21] | 21.2 % | - | - | - | - | -0.048 | -164 [-364 to 45] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 166 | 19.9 % [14-27] | 28.9 % | 43.5 % | no / no | 20.1 % | no / no | -0.049 [-0.633 to +0.308] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 166 | 20.5 % [15-27] | 29.5 % | - | - | - | - | -0.032 | -143 [-1,699 to 969] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 6201 | 15.6 % [15-17] | 21.7 % | 43.5 % | no / no | 15.7 % | no / no | -0.122 [-0.168 to -0.076] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 6340 | 19.7 % [19-21] | 21.2 % | - | - | - | - | -0.053 | -181 [-363 to 4] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 166 | 19.9 % [14-27] | 28.9 % | 43.5 % | no / no | 20.1 % | no / no | -0.110 [-0.627 to +0.222] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 166 | 20.5 % [15-27] | 29.5 % | - | - | - | - | -0.120 | -424 [-2,084 to 736] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 6201 | 15.6 % [15-17] | 21.7 % | 43.5 % | no / no | 15.7 % | no / no | -0.124 [-0.174 to -0.076] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 6340 | 19.7 % [19-21] | 21.2 % | - | - | - | - | -0.057 | -196 [-383 to -14] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 163 | 19.6 % [14-26] | 29.4 % | 43.5 % | no / no | 20.4 % | no / no | -0.064 [-0.633 to +0.292] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 163 | 20.9 % [15-28] | 30.1 % | - | - | - | - | -0.034 | -150 [-1,699 to 997] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 5936 | 16.2 % [15-17] | 22.6 % | 43.5 % | no / no | 16.3 % | no / no | -0.123 [-0.171 to -0.073] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 5936 | 20.9 % [20-22] | 22.5 % | - | - | - | - | -0.051 | -172 [-365 to 34] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 166 | 44.0 % [37-52] | 26.5 % | 61.1 % | no / no | 47.5 % | no / no | -0.112 [-0.602 to +0.169] | - |
| X5 A2 + D4 | REAL_OPTION premium | 166 | 46.4 % [39-54] | 24.7 % | - | - | - | - | -0.064 | -222 [-1,470 to 651] |
| X5 A2 + D4 | underlying (MODELLED set) | 6201 | 39.4 % [38-41] | 19.6 % | 61.1 % | no / no | 42.4 % | no / no | -0.128 [-0.167 to -0.090] | - |
| X5 A2 + D4 | MODELLED premium | 6340 | 39.8 % [39-41] | 19.1 % | - | - | - | - | -0.059 | -214 [-369 to -63] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 163 | 19.6 % [14-26] | 29.4 % | 43.5 % | no / no | 20.4 % | no / no | -0.119 [-0.627 to +0.216] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 163 | 20.9 % [15-28] | 30.1 % | - | - | - | - | -0.123 | -436 [-2,084 to 756] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 5936 | 16.2 % [15-17] | 22.6 % | 43.5 % | no / no | 16.3 % | no / no | -0.125 [-0.176 to -0.073] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 5936 | 20.9 % [20-22] | 22.5 % | - | - | - | - | -0.055 | -187 [-384 to 21] |

### D-19 three measures - STOCK_PE - development

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | +0.011 [-0.240 to +0.185] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.233 | 622 [-805 to 1,602] |
| B0 baseline (live rules) | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.073 [-0.106 to -0.040] | - |
| B0 baseline (live rules) | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.018 | -56 [-211 to 101] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | +0.008 [-0.244 to +0.180] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.253 | 653 [-858 to 1,722] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.075 [-0.108 to -0.041] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.017 | -58 [-231 to 116] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | -0.044 [-0.344 to +0.162] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.219 | 571 [-933 to 1,611] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.080 [-0.127 to -0.035] | - |
| D2 hold for T3, static stop | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.011 | -42 [-243 to 164] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | -0.069 [-0.221 to +0.036] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.001 | -54 [-827 to 495] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.091 [-0.115 to -0.069] | - |
| D3 exit all at T1, static stop | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.042 | -127 [-252 to -7] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 155 | 64.5 % [57-72] | 12.3 % | 75.2 % | no / no | 62.9 % | yes / no | -0.033 [-0.232 to +0.107] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 156 | 48.1 % [40-56] | 15.4 % | - | - | - | - | +0.119 | 297 [-798 to 1,041] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 20182 | 59.2 % [58-60] | 12.1 % | 74.9 % | no / no | 59.8 % | no / no | -0.085 [-0.112 to -0.057] | - |
| D4 book half at T1, rest live | MODELLED premium | 20738 | 41.3 % [41-42] | 20.0 % | - | - | - | - | -0.029 | -87 [-225 to 46] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 155 | 45.2 % [38-53] | 18.1 % | 61.1 % | no / no | 43.6 % | yes / no | +0.027 [-0.296 to +0.252] | - |
| A1 re-price at activation | REAL_OPTION premium | 156 | 46.8 % [39-55] | 15.4 % | - | - | - | - | +0.229 | 575 [-850 to 1,559] |
| A1 re-price at activation | underlying (MODELLED set) | 20183 | 41.0 % [40-42] | 19.7 % | 61.1 % | no / no | 41.9 % | no / no | -0.087 [-0.130 to -0.043] | - |
| A1 re-price at activation | MODELLED premium | 20735 | 40.2 % [40-41] | 19.2 % | - | - | - | - | -0.016 | -48 [-212 to 118] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 155 | 45.2 % [38-53] | 18.1 % | 61.1 % | no / no | 43.6 % | yes / no | +0.027 [-0.296 to +0.252] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 156 | 47.4 % [40-55] | 15.4 % | - | - | - | - | +0.228 | 573 [-841 to 1,552] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 20183 | 41.0 % [40-42] | 19.7 % | 61.1 % | no / no | 41.9 % | no / no | -0.087 [-0.130 to -0.043] | - |
| A2 re-price at activation + theta | MODELLED premium | 20735 | 40.6 % [40-41] | 19.1 % | - | - | - | - | -0.016 | -49 [-214 to 115] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 155 | 61.3 % [53-69] | 15.5 % | 68.9 % | no / no | 57.1 % | yes / no | +0.033 [-0.285 to +0.259] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 153 | 60.8 % [53-68] | 14.4 % | - | - | - | - | +0.217 | 545 [-764 to 1,467] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 20183 | 53.3 % [53-54] | 18.6 % | 67.8 % | no / no | 53.9 % | no / no | -0.087 [-0.128 to -0.046] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 20463 | 52.6 % [52-53] | 18.4 % | - | - | - | - | -0.015 | -44 [-212 to 108] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 155 | 61.3 % [53-69] | 15.5 % | 68.9 % | no / no | 57.1 % | yes / no | +0.033 [-0.285 to +0.259] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 153 | 60.8 % [53-68] | 14.4 % | - | - | - | - | +0.216 | 539 [-764 to 1,458] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 20183 | 53.3 % [53-54] | 18.6 % | 67.8 % | no / no | 53.9 % | no / no | -0.087 [-0.128 to -0.046] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 20466 | 53.3 % [53-54] | 18.2 % | - | - | - | - | -0.014 | -43 [-210 to 109] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 24 | 25.0 % [12-45] | 66.7 % | 34.0 % | no / no | 30.6 % | no / no | -0.603 [-0.930 to -0.272] | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 0 | - | - | - | - | - | - | - | - |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 155 | 24.5 % [18-32] | 16.1 % | 46.4 % | no / no | 16.8 % | yes / yes | -0.044 [-0.277 to +0.130] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 156 | 35.9 % [29-44] | 17.3 % | - | - | - | - | +0.291 | 717 [-804 to 1,776] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 20182 | 12.2 % [12-13] | 16.3 % | 44.6 % | no / no | 12.5 % | no / no | -0.079 [-0.124 to -0.035] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 20738 | 21.4 % [21-22] | 22.6 % | - | - | - | - | -0.017 | -52 [-222 to 125] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 146 | 67.8 % [60-75] | 12.3 % | 75.8 % | no / no | 65.8 % | yes / no | +0.025 [-0.229 to +0.203] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 146 | 51.4 % [43-59] | 16.4 % | - | - | - | - | +0.274 | 708 [-816 to 1,716] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 19304 | 61.1 % [60-62] | 12.5 % | 75.2 % | no / no | 61.8 % | no / no | -0.072 [-0.105 to -0.038] | - |
| E1 no activation after 14:45 | MODELLED premium | 19305 | 44.0 % [43-45] | 21.4 % | - | - | - | - | -0.012 | -37 [-194 to 128] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 93 | 66.7 % [57-75] | 17.2 % | 74.2 % | no / no | 67.4 % | no / no | +0.089 [-0.265 to +0.386] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 93 | 60.2 % [50-70] | 20.4 % | - | - | - | - | +0.442 | 1,109 [-1,060 to 2,850] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 14351 | 65.8 % [65-66] | 15.2 % | 75.0 % | no / no | 66.3 % | no / no | -0.066 [-0.111 to -0.024] | - |
| E2 no activation after 12:30 | MODELLED premium | 14352 | 49.8 % [49-51] | 25.5 % | - | - | - | - | +0.007 | 22 [-197 to 224] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 155 | 27.1 % [21-35] | 23.2 % | 43.5 % | no / no | 16.9 % | yes / yes | -0.036 [-0.288 to +0.140] | - |
| X1 A2 + C2 | REAL_OPTION premium | 156 | 35.3 % [28-43] | 16.7 % | - | - | - | - | +0.270 | 632 [-840 to 1,663] |
| X1 A2 + C2 | underlying (MODELLED set) | 20183 | 15.3 % [15-16] | 22.4 % | 43.5 % | no / no | 15.7 % | no / no | -0.092 [-0.141 to -0.043] | - |
| X1 A2 + C2 | MODELLED premium | 20735 | 20.4 % [20-21] | 21.6 % | - | - | - | - | -0.014 | -43 [-220 to 142] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 155 | 27.1 % [21-35] | 23.2 % | 43.5 % | no / no | 16.9 % | yes / yes | -0.017 [-0.304 to +0.184] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 156 | 35.3 % [28-43] | 16.7 % | - | - | - | - | +0.197 | 448 [-883 to 1,381] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 20183 | 15.3 % [15-16] | 22.4 % | 43.5 % | no / no | 15.7 % | no / no | -0.090 [-0.136 to -0.043] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 20735 | 20.4 % [20-21] | 21.6 % | - | - | - | - | -0.018 | -56 [-222 to 112] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 155 | 27.1 % [21-35] | 23.2 % | 43.5 % | no / no | 16.9 % | yes / yes | -0.030 [-0.386 to +0.205] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 156 | 35.3 % [28-43] | 16.7 % | - | - | - | - | +0.120 | 251 [-1,089 to 1,147] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 20183 | 15.3 % [15-16] | 22.4 % | 43.5 % | no / no | 15.7 % | no / no | -0.093 [-0.144 to -0.043] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 20735 | 20.4 % [20-21] | 21.6 % | - | - | - | - | -0.023 | -74 [-250 to 104] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 146 | 28.8 % [22-37] | 24.0 % | 43.5 % | no / no | 17.8 % | yes / yes | -0.006 [-0.313 to +0.197] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 146 | 37.7 % [30-46] | 17.8 % | - | - | - | - | +0.236 | 522 [-912 to 1,476] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 19305 | 15.9 % [15-16] | 23.3 % | 43.5 % | no / no | 16.3 % | no / no | -0.089 [-0.136 to -0.042] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 19302 | 21.9 % [21-22] | 23.1 % | - | - | - | - | -0.013 | -38 [-201 to 134] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 155 | 45.2 % [38-53] | 18.1 % | 61.1 % | no / no | 43.6 % | yes / no | -0.019 [-0.292 to +0.169] | - |
| X5 A2 + D4 | REAL_OPTION premium | 156 | 47.4 % [40-55] | 15.4 % | - | - | - | - | +0.117 | 262 [-819 to 1,010] |
| X5 A2 + D4 | underlying (MODELLED set) | 20183 | 41.0 % [40-42] | 19.7 % | 61.1 % | no / no | 41.9 % | no / no | -0.094 [-0.132 to -0.056] | - |
| X5 A2 + D4 | MODELLED premium | 20735 | 40.6 % [40-41] | 19.1 % | - | - | - | - | -0.027 | -82 [-223 to 58] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 146 | 28.8 % [22-37] | 24.0 % | 43.5 % | no / no | 17.8 % | yes / yes | -0.019 [-0.392 to +0.216] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 146 | 37.7 % [30-46] | 17.8 % | - | - | - | - | +0.153 | 312 [-1,157 to 1,247] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 19305 | 15.9 % [15-16] | 23.3 % | 43.5 % | no / no | 16.3 % | no / no | -0.092 [-0.145 to -0.042] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 19302 | 21.9 % [21-22] | 23.1 % | - | - | - | - | -0.017 | -57 [-236 to 121] |

### D-19 three measures - STOCK_PE - held_out

| Variant | Measure | n | T1 before stop [95 %] | Stop first | No-skill untimed | Beats untimed (point / CI) | No-skill timed | Beats timed (point / CI) | Net R [session 95 %] | Net Rs/lot [session 95 %] |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 baseline (live rules) | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.149 [-0.206 to +0.314] | - |
| B0 baseline (live rules) | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.447 | 1,387 [-607 to 2,418] |
| B0 baseline (live rules) | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.076 [-0.134 to -0.018] | - |
| B0 baseline (live rules) | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.020 | -72 [-357 to 217] |
| D1 stop to cost at T1, no trailing | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.155 [-0.206 to +0.321] | - |
| D1 stop to cost at T1, no trailing | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.549 | 1,691 [-492 to 2,782] |
| D1 stop to cost at T1, no trailing | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.075 [-0.134 to -0.016] | - |
| D1 stop to cost at T1, no trailing | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.014 | -51 [-367 to 259] |
| D2 hold for T3, static stop | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.309 [-0.132 to +0.531] | - |
| D2 hold for T3, static stop | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.650 | 2,023 [-329 to 3,225] |
| D2 hold for T3, static stop | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.074 [-0.153 to +0.005] | - |
| D2 hold for T3, static stop | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.015 | -59 [-412 to 291] |
| D3 exit all at T1, static stop | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.034 [-0.155 to +0.109] | - |
| D3 exit all at T1, static stop | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.277 | 852 [-322 to 1,353] |
| D3 exit all at T1, static stop | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.097 [-0.137 to -0.061] | - |
| D3 exit all at T1, static stop | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.051 | -159 [-375 to 47] |
| D4 book half at T1, rest live | underlying (REAL_OPTION set) | 240 | 74.2 % [68-79] | 3.3 % | 77.9 % | no / no | 65.9 % | yes / yes | +0.085 [-0.183 to +0.204] | - |
| D4 book half at T1, rest live | REAL_OPTION premium | 241 | 64.7 % [58-70] | 6.6 % | - | - | - | - | +0.339 | 1,048 [-495 to 1,810] |
| D4 book half at T1, rest live | underlying (MODELLED set) | 6037 | 54.1 % [53-55] | 11.2 % | 74.3 % | no / no | 56.3 % | no / no | -0.090 [-0.137 to -0.044] | - |
| D4 book half at T1, rest live | MODELLED premium | 6175 | 37.2 % [36-38] | 17.5 % | - | - | - | - | -0.035 | -116 [-359 to 119] |
| A1 re-price at activation | underlying (REAL_OPTION set) | 240 | 60.4 % [54-66] | 5.4 % | 61.1 % | no / no | 43.8 % | yes / yes | +0.344 [-0.158 to +0.596] | - |
| A1 re-price at activation | REAL_OPTION premium | 241 | 63.5 % [57-69] | 6.6 % | - | - | - | - | +0.457 | 1,499 [-559 to 2,589] |
| A1 re-price at activation | underlying (MODELLED set) | 6037 | 36.6 % [35-38] | 17.3 % | 61.1 % | no / no | 38.6 % | no / no | -0.081 [-0.163 to +0.007] | - |
| A1 re-price at activation | MODELLED premium | 6174 | 36.0 % [35-37] | 16.9 % | - | - | - | - | -0.020 | -71 [-376 to 236] |
| A2 re-price at activation + theta | underlying (REAL_OPTION set) | 240 | 60.4 % [54-66] | 5.4 % | 61.1 % | no / no | 43.8 % | yes / yes | +0.344 [-0.158 to +0.596] | - |
| A2 re-price at activation + theta | REAL_OPTION premium | 241 | 63.5 % [57-69] | 6.6 % | - | - | - | - | +0.444 | 1,456 [-689 to 2,565] |
| A2 re-price at activation + theta | underlying (MODELLED set) | 6037 | 36.6 % [35-38] | 17.3 % | 61.1 % | no / no | 38.6 % | no / no | -0.081 [-0.163 to +0.007] | - |
| A2 re-price at activation + theta | MODELLED premium | 6173 | 36.4 % [35-38] | 16.9 % | - | - | - | - | -0.021 | -74 [-379 to 229] |
| B1 A1 + sqrt(time left) | underlying (REAL_OPTION set) | 240 | 72.9 % [67-78] | 5.4 % | 67.3 % | yes / no | 55.1 % | yes / yes | +0.287 [-0.197 to +0.524] | - |
| B1 A1 + sqrt(time left) | REAL_OPTION premium | 241 | 76.8 % [71-82] | 6.6 % | - | - | - | - | +0.432 | 1,404 [-495 to 2,370] |
| B1 A1 + sqrt(time left) | underlying (MODELLED set) | 6037 | 49.6 % [48-51] | 16.7 % | 68.5 % | no / no | 52.1 % | no / no | -0.090 [-0.166 to -0.013] | - |
| B1 A1 + sqrt(time left) | MODELLED premium | 6085 | 49.3 % [48-51] | 16.5 % | - | - | - | - | -0.031 | -114 [-392 to 181] |
| B2 A2 + sqrt(time left) | underlying (REAL_OPTION set) | 240 | 72.9 % [67-78] | 5.4 % | 67.3 % | yes / no | 55.1 % | yes / yes | +0.287 [-0.197 to +0.524] | - |
| B2 A2 + sqrt(time left) | REAL_OPTION premium | 241 | 76.8 % [71-82] | 6.6 % | - | - | - | - | +0.431 | 1,400 [-484 to 2,362] |
| B2 A2 + sqrt(time left) | underlying (MODELLED set) | 6037 | 49.6 % [48-51] | 16.7 % | 68.5 % | no / no | 52.1 % | no / no | -0.090 [-0.166 to -0.013] | - |
| B2 A2 + sqrt(time left) | MODELLED premium | 6084 | 50.1 % [49-51] | 16.5 % | - | - | - | - | -0.031 | -112 [-391 to 183] |
| C1 skip if T1 < 1.3R | underlying (REAL_OPTION set) | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | REAL_OPTION premium | 0 | - | - | - | - | - | - | - | - |
| C1 skip if T1 < 1.3R | underlying (MODELLED set) | 7 | 57.1 % [25-84] | 42.9 % | 33.4 % | yes / no | 32.8 % | yes / no | +0.155 [-0.655 to +1.184] | - |
| C1 skip if T1 < 1.3R | MODELLED premium | 1 | 0.0 % [0-79] | 0.0 % | - | - | - | - | -0.284 | -199 [n/a] |
| C2 raise T1 to 1.3R | underlying (REAL_OPTION set) | 240 | 25.4 % [20-31] | 4.2 % | 47.2 % | no / no | 16.4 % | yes / yes | +0.279 [-0.137 to +0.490] | - |
| C2 raise T1 to 1.3R | REAL_OPTION premium | 241 | 40.7 % [35-47] | 7.1 % | - | - | - | - | +0.513 | 1,563 [-393 to 2,639] |
| C2 raise T1 to 1.3R | underlying (MODELLED set) | 6037 | 9.3 % [9-10] | 14.1 % | 44.4 % | no / no | 9.9 % | no / no | -0.073 [-0.151 to +0.008] | - |
| C2 raise T1 to 1.3R | MODELLED premium | 6175 | 17.2 % [16-18] | 19.4 % | - | - | - | - | -0.016 | -61 [-374 to 253] |
| E1 no activation after 14:45 | underlying (REAL_OPTION set) | 236 | 75.4 % [70-80] | 3.4 % | 77.9 % | no / no | 66.7 % | yes / yes | +0.150 [-0.206 to +0.314] | - |
| E1 no activation after 14:45 | REAL_OPTION premium | 236 | 66.1 % [60-72] | 6.8 % | - | - | - | - | +0.456 | 1,413 [-636 to 2,424] |
| E1 no activation after 14:45 | underlying (MODELLED set) | 5693 | 56.4 % [55-58] | 11.8 % | 74.7 % | no / no | 58.9 % | no / no | -0.076 [-0.135 to -0.020] | - |
| E1 no activation after 14:45 | MODELLED premium | 5693 | 39.9 % [39-41] | 18.9 % | - | - | - | - | -0.016 | -63 [-372 to 241] |
| E2 no activation after 12:30 | underlying (REAL_OPTION set) | 179 | 81.6 % [75-87] | 2.8 % | 77.5 % | yes / no | 70.2 % | yes / yes | +0.241 [-0.178 to +0.385] | - |
| E2 no activation after 12:30 | REAL_OPTION premium | 179 | 76.5 % [70-82] | 7.3 % | - | - | - | - | +0.614 | 1,873 [-597 to 2,749] |
| E2 no activation after 12:30 | underlying (MODELLED set) | 4067 | 59.3 % [58-61] | 15.1 % | 74.4 % | no / no | 63.2 % | no / no | -0.096 [-0.163 to -0.030] | - |
| E2 no activation after 12:30 | MODELLED premium | 4067 | 43.7 % [42-45] | 23.9 % | - | - | - | - | -0.027 | -121 [-465 to 241] |
| X1 A2 + C2 | underlying (REAL_OPTION set) | 240 | 32.9 % [27-39] | 5.8 % | 43.5 % | no / no | 16.0 % | yes / yes | +0.365 [-0.171 to +0.628] | - |
| X1 A2 + C2 | REAL_OPTION premium | 241 | 39.4 % [34-46] | 7.1 % | - | - | - | - | +0.499 | 1,626 [-485 to 2,765] |
| X1 A2 + C2 | underlying (MODELLED set) | 6037 | 12.1 % [11-13] | 18.9 % | 43.5 % | no / no | 12.5 % | no / no | -0.079 [-0.168 to +0.017] | - |
| X1 A2 + C2 | MODELLED premium | 6173 | 16.3 % [15-17] | 18.6 % | - | - | - | - | -0.020 | -76 [-397 to 246] |
| X2 A2 + C2 + D4 | underlying (REAL_OPTION set) | 240 | 32.9 % [27-39] | 5.8 % | 43.5 % | no / no | 16.0 % | yes / yes | +0.338 [-0.175 to +0.587] | - |
| X2 A2 + C2 + D4 | REAL_OPTION premium | 241 | 39.4 % [34-46] | 7.1 % | - | - | - | - | +0.439 | 1,426 [-513 to 2,443] |
| X2 A2 + C2 + D4 | underlying (MODELLED set) | 6037 | 12.1 % [11-13] | 18.9 % | 43.5 % | no / no | 12.5 % | no / no | -0.082 [-0.167 to +0.007] | - |
| X2 A2 + C2 + D4 | MODELLED premium | 6173 | 16.3 % [15-17] | 18.6 % | - | - | - | - | -0.027 | -97 [-396 to 201] |
| X3 A2 + C2 + D3 | underlying (REAL_OPTION set) | 240 | 32.9 % [27-39] | 5.8 % | 43.5 % | no / no | 16.0 % | yes / yes | +0.379 [-0.139 to +0.637] | - |
| X3 A2 + C2 + D3 | REAL_OPTION premium | 241 | 39.4 % [34-46] | 7.1 % | - | - | - | - | +0.473 | 1,512 [-380 to 2,415] |
| X3 A2 + C2 + D3 | underlying (MODELLED set) | 6037 | 12.1 % [11-13] | 18.9 % | 43.5 % | no / no | 12.5 % | no / no | -0.088 [-0.176 to +0.005] | - |
| X3 A2 + C2 + D3 | MODELLED premium | 6173 | 16.3 % [15-17] | 18.6 % | - | - | - | - | -0.030 | -109 [-427 to 201] |
| X4 A2 + C2 + D4 + E1 | underlying (REAL_OPTION set) | 236 | 33.5 % [28-40] | 5.9 % | 43.5 % | no / no | 16.3 % | yes / yes | +0.343 [-0.175 to +0.587] | - |
| X4 A2 + C2 + D4 + E1 | REAL_OPTION premium | 236 | 40.3 % [34-47] | 7.2 % | - | - | - | - | +0.448 | 1,453 [-539 to 2,449] |
| X4 A2 + C2 + D4 + E1 | underlying (MODELLED set) | 5693 | 12.8 % [12-14] | 20.0 % | 43.5 % | no / no | 13.3 % | no / no | -0.082 [-0.173 to +0.005] | - |
| X4 A2 + C2 + D4 + E1 | MODELLED premium | 5692 | 17.6 % [17-19] | 20.1 % | - | - | - | - | -0.023 | -88 [-410 to 223] |
| X5 A2 + D4 | underlying (REAL_OPTION set) | 240 | 60.4 % [54-66] | 5.4 % | 61.1 % | no / no | 43.8 % | yes / yes | +0.250 [-0.154 to +0.443] | - |
| X5 A2 + D4 | REAL_OPTION premium | 241 | 63.5 % [57-69] | 6.6 % | - | - | - | - | +0.338 | 1,102 [-546 to 1,912] |
| X5 A2 + D4 | underlying (MODELLED set) | 6037 | 36.6 % [35-38] | 17.3 % | 61.1 % | no / no | 38.6 % | no / no | -0.093 [-0.164 to -0.021] | - |
| X5 A2 + D4 | MODELLED premium | 6173 | 36.4 % [35-38] | 16.9 % | - | - | - | - | -0.035 | -119 [-372 to 130] |
| X6 A2 + C2 + D3 + E1 | underlying (REAL_OPTION set) | 236 | 33.5 % [28-40] | 5.9 % | 43.5 % | no / no | 16.3 % | yes / yes | +0.384 [-0.139 to +0.637] | - |
| X6 A2 + C2 + D3 + E1 | REAL_OPTION premium | 236 | 40.3 % [34-47] | 7.2 % | - | - | - | - | +0.483 | 1,541 [-402 to 2,415] |
| X6 A2 + C2 + D3 + E1 | underlying (MODELLED set) | 5693 | 12.8 % [12-14] | 20.0 % | 43.5 % | no / no | 13.3 % | no / no | -0.088 [-0.184 to +0.002] | - |
| X6 A2 + C2 + D3 + E1 | MODELLED premium | 5692 | 17.6 % [17-19] | 20.1 % | - | - | - | - | -0.027 | -102 [-428 to 217] |
