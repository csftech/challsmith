[English version below（下方有英文版）](#english)

# 歡迎來到 challsmith 練習環境

這台 VM 上的 CTFd 是你解題、送 flag 的地方，攻擊則從另一台 Kali VM 發動。

## 開始之前
1. 在這台 VM 的瀏覽器開啟 [http://127.0.0.1:8000](http://127.0.0.1:8000)，也就是這個頁面。
2. 按右上角的 Register 註冊自己的帳號。每個人的題目環境與 flag 都不同，請不要共用帳號。
3. 確認 Kali VM 和這台 VM 在同一個虛擬網路裡，Kali 要連得到這台 VM 的 IP。

## 怎麼解一題
1. 在 Challenges 頁面點開題目，按下 Launch the challenge，建立你自己的題目環境。
2. 等幾秒後，題目下方會出現連線位址，例如 `http://192.168.56.20:32768` 或 `nc 192.168.56.20 32768`。
3. 從 Kali 連這個位址解題，這台 VM 的瀏覽器也開得了。
4. flag 的格式是 `CTF{...}`，找到後貼回題目送出。

## 題目環境的規則
- 題目環境預設約 10 分鐘後自動關閉，實際時間以題目顯示的倒數為準，時間快到時可以按 Renew 延長。已經關閉的話就再啟動一次，新的環境是全新的，port 也會改變，之前的進度不會保留。
- 只攻擊題目給的位址與 port，不要掃描或攻擊這台 VM 的其他服務、CTFd 本身或其他人的題目環境。
- 連線位址如果顯示成 `http://VM-IP:32768`，代表系統沒偵測到這台 VM 的 IP。請在終端機執行 `ip -4 addr` 查出 IP，再自行替換 `VM-IP`。

## 這台 VM 的限制
- 這台 VM 連不到網際網路，也連不到公司內網。要查資料或下載工具，請用 Kali 或自己的電腦。
- 已安裝 Burp Suite，第一次啟動時請選 Community Edition。BApp Store 與更新無法使用。

## 遇到問題
題目環境啟動失敗或連不上時，先按 Destroy 關掉題目環境，再重新啟動，仍然不行請聯絡出題者。

---

<a id="english"></a>

# Welcome to the challsmith training environment

CTFd on this VM is where you solve challenges and submit flags. The attacks themselves are launched from a separate Kali VM.

## Before you start
1. Open [http://127.0.0.1:8000](http://127.0.0.1:8000) in the browser on this VM. That is this page.
2. Click Register in the top right corner and create your own account. Every trainee gets their own challenge instance and flag, so please do not share accounts.
3. Make sure the Kali VM and this VM are on the same virtual network, and that Kali can reach the IP address of this VM.

## How to solve a challenge
1. Open a challenge on the Challenges page and click Launch the challenge to create your own instance.
2. After a few seconds the connection address appears below the challenge description, for example `http://192.168.56.20:32768` or `nc 192.168.56.20 32768`.
3. Connect to that address from Kali to solve the challenge. The browser on this VM can open it too.
4. The flag format is `CTF{...}`. When you find it, paste it into the challenge and submit.

## Rules for challenge instances
- An instance shuts down automatically after about 10 minutes by default; the countdown on the challenge shows the actual time, and Renew extends it before it runs out. Once it has shut down, launch it again: the new instance is fresh and uses a different port, so earlier progress is not kept.
- Only attack the address and port the challenge gives you. Do not scan or attack other services on this VM, CTFd itself, or other trainees' instances.
- If the connection address shows up as `http://VM-IP:32768`, the system could not detect the IP of this VM. Run `ip -4 addr` in a terminal to find the IP, then replace `VM-IP` yourself.

## Limits of this VM
- This VM cannot reach the internet or the company network. To look things up or download tools, use Kali or your own computer.
- Burp Suite is installed. Choose Community Edition the first time you start it. The BApp Store and updates are not available.

## Having trouble
If an instance fails to start or you cannot connect to it, click Destroy to shut it down and launch it again. If that still does not work, contact the challenge author.
