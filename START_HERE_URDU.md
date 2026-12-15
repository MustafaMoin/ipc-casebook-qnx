# Mustafa — IPC Casebook for QNX yahan se shuru karein

**Ab ek working local host application tayyar hai.** Is mein analysis engine, browser interface ka code, local API, command-line tools, reports aur evidence ZIP export/replay shamil hain. Shuru mein aap iske **6 synthetic examples** chala sakte hain; in ke liye QNX install karna zaroori nahi.

Ek zaroori status: asli QNX par native sample ka build aur run **abhi verify nahi hua**. Yahan `qcc` aur QEMU available nahi thay. Examples ke numbers banaye gaye test inputs hain; unhein QNX ki measured performance nahi kehna.

## 1. Windows par application kaise kholni hai

1. Project ZIP ko **Extract All** karke ek folder mein nikaalein. Application ZIP ke andar se na chalayein.
2. Computer par **Python 3.10 ya us se naya version** hona chahiye.
3. Extracted folder mein **START_WINDOWS.bat** par double-click karein.
4. Command window khuli rehne dein. Browser mein local application khul jayegi, ya terminal mein diya hua address khol dein.

Launcher khud available local port choose karega. Terminal mein jo exact address aaye woh use karein. Seedha `python -m ipc_casebook serve` chalane par default port 8765 hota hai.

Agar double-click se shuru nahi hoti, isi project folder mein PowerShell khol kar ye commands chalayein:

```powershell
py -3 --version
py -3 -m ipc_casebook serve --open
```

Agar `py` command available nahi lekin `python` hai:

```powershell
python --version
python -m ipc_casebook serve --open
```

**Host examples ke liye:** API key, paid AI subscription, `pip install`, Node installation ya QNX SDK ki zaroorat nahi. Python runtime chahiye. Windows launcher diya gaya hai; is development environment mein actual Windows browser walkthrough nahi hua.

## 2. Sab se pehle ye chaar examples dekhein

Application mein **Explore examples** kholein:

| Example | Aap kya dekhein ge |
| --- | --- |
| **Slow synchronous telemetry** | Request apne declared time budget se late hoti hai; us ke andar telemetry call dikhai deti hai. |
| **Deferred telemetry candidate** | Comparison ka candidate jo timing ke saath response aur work-item checks bhi satisfy karta hai. |
| **Fast but incorrect change** | Timing chhoti hai, lekin background work missing/duplicate hai. Is liye verdict fail aata hai. |
| **Incomplete recording** | Recording mein zaroori evidence missing hai. Tool isay inconclusive rakhta hai. |

Baaki do examples **Healthy request path** aur **Different workload** hain. Different workload se samajh aaye ga ke har do runs ko valid improvement comparison nahi kaha ja sakta.

Har example par **synthetic** ka label rehna chahiye. Iska matlab hai ke data engine aur workflow ko test karne ke liye banaya gaya hai.

## 3. Platform ko kaise use karna hai

### Investigate

Ek request select karein. Timeline mein uski call aur nested operations dekhein. Finding khol kar original event references, observation, hypothesis aur next check parhein.

Misal ke taur par tool keh sakta hai ke declared call budget cross hua. Nested telemetry interval investigation ka sabab de sakta hai, lekin is se har scheduler issue ya deadlock automatically prove nahi hota.

### Compare runs

Baseline aur candidate select karein, phir **Compare evidence** use karein. Sirf faster number na dekhein. Ye bhi dekhein:

- Kya dono runs ka workload aur relevant configuration comparable hai?
- Kya expected response values barqarar hain?
- Kya expected telemetry identities complete hui hain?
- Kya koi item missing, duplicate, failed ya rejected hai?
- Agar sink payload records diye gaye hain, kya values aur delivery count bhi match karte hain?

**Fast but incorrect change** isi baat ka demo hai: chhoti timing ke bawajood wrong behavior pass nahi hona chahiye.

### Evidence package

Is tab se original capture JSON, readable HTML report ya case ZIP download karein. Comparison include karne par us comparison ki dono analysis revisions preserve hoti hain.

ZIP ko dobara import karke case replay kiya ja sakta hai. Replay original inputs aur policy se analysis dobara nikalta hai. Successful replay se synthetic data asli QNX capture nahi ban jata.

## 4. Command line ka ek seedha demo

Project folder ke PowerShell mein:

```powershell
py -3 -m ipc_casebook examples baseline --out demo/baseline.json
py -3 -m ipc_casebook analyze demo/baseline.json --out demo/analysis.json --report demo/report.html
```

Ab `demo/report.html` browser mein kholein. Ye local report hai. Is exercise mein baseline ka failing verdict expected hai, kyun ke example intentionally late request dikhata hai.

Poora comparison aur clean ZIP replay step-by-step [CODELAB.md](docs/CODELAB.md) mein diya gaya hai.

## 5. Kya verify ho chuka hai, aur kya baqi hai?

| Hissa | Is release ka status |
| --- | --- |
| Host analysis, CLI, local API aur storage | Implemented; automated host checks pass. Final count packaged validation report mein dekhein. |
| Synthetic examples, negative cases, comparison aur ZIP replay | Implemented aur host tests mein checked. |
| UI HTML/CSS/JavaScript | Implemented; source/syntax aur API checks kiye gaye. |
| UI ka actual rendered-browser walkthrough | **NOT_RUN** — yahan usable browser nahi tha aur cloud browser workspace service tak connect nahi kar saka. Apne browser mein pehla walkthrough karna baqi hai. |
| Native QNX sample | Actual QNX APIs wala C source diya gaya hai; build/run **UNVERIFIED**. |
| Public GitHub/GitLab repository | Abhi publish nahi hua. |
| Demo video / YouTube upload | Abhi record ya upload nahi hua. |
| Devpost submission | Abhi submit nahi hui. |

Isliye isay tested host implementation samjhein, aur native QNX verification ko agla engineering gate rakhein. Prize ya sponsor adoption ki guarantee koi file ya model nahi de sakta.

## 6. Aapka agla practical kaam

**Pehla:** Application Windows par khol kar examples ka poora flow dekhein. Request selection, evidence panel, comparison, report aur ZIP download check karein. Agar error aaye to exact error aur relevant screenshot preserve karein.

**Doosra:** [QNX_SETUP.md](docs/QNX_SETUP.md) ke mutabiq authorized QNX SDK aur target setup karein jab native validation karni ho. Supplied native sample **ek process ke andar role threads** use karta hai; isay three-process isolation demo na kahen.

**Teesra:** Actual native build/run hone par uske logs, capture files, toolchain details, source revision aur response/telemetry evidence preserve karein. Us waqt hi actual timing results report karein.

**Chautha:** [DEMO_AND_SUBMISSION.md](docs/DEMO_AND_SUBMISSION.md) mein English demo script aur current built-scope Devpost draft diya gaya hai. UI walkthrough ke baad actual video record karein. Public repository/video links tab bharein jab woh waqai publish ho chuke hon.

Abhi sab se pehla action **START_WINDOWS.bat kholna aur Slow synchronous telemetry example chalana** hai.

## 7. Agar koi setup error aaye

| Error | Kya karein |
| --- | --- |
| `py` ya `python` command nahi milti | Python 3.10+ install/select karein; phir terminal dobara kholein. |
| `No module named ipc_casebook` | PowerShell ko us extracted folder mein kholein jahan `ipc_casebook` folder hai. |
| Port busy hai | Neeche doosra port use karein. |
| Token expired hai | Server restart ke baad browser page reload karein. |
| QNX compiler nahi milta | Host examples chal sakte hain; native build ke liye alag SDK setup chahiye. |
| Imported run ID conflict karta hai | Purana original preserve karein; genuinely naye capture ko naya run ID dein. |

Doosra port:

```powershell
py -3 -m ipc_casebook serve --port 8766 --open
```

Application band karne ke liye terminal mein **Ctrl+C** dabayein. Saved cases local data directory mein rehte hain. Public repository ya competition submission apne aap create nahi hoti.
