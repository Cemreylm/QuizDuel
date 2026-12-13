
const socket = io();
const $ = id => document.getElementById(id);

let roomCode = "";
let currentRound = "";
let selectedAnswer = -1;
let timerInterval;
let notificationTimer;
let isHost = false;

function showScreen(id) {
    document.querySelectorAll(".screen").forEach(screen => {
        screen.classList.add("hidden");
    });

    $(id).classList.remove("hidden");
}

function notify(message) {
    const box = $("notification");
    box.textContent = message;
    box.classList.remove("hidden");

    clearTimeout(notificationTimer);

    notificationTimer = setTimeout(() => {
        box.classList.add("hidden");
    }, 4000);
}

function playerName() {
    return $("player-name").value.trim();
}

function renderPlayers(id, players) {
    const container = $(id);
    container.replaceChildren();

    players.forEach((player, index) => {
        const card = document.createElement("div");
        card.className = "player-card";

        const avatar = document.createElement("div");
        avatar.textContent = index === 0 ? "⚡" : "🔥";
        avatar.style.fontSize = "30px";

        const name = document.createElement("strong");
        name.textContent = player.name;

        const score = document.createElement("span");
        score.className = "score";
        score.textContent = player.score;

        card.append(avatar, name, score);
        container.appendChild(card);
    });
}

$("create-btn").onclick = () => {
    if (!playerName()) {
        return notify("Önce adını yaz!");
    }

    if (!socket.connected) {
        return notify("Sunucuya bağlanılıyor...");
    }

    socket.emit("create_room", {
        name: playerName()
    });
};

$("join-btn").onclick = () => {
    const code = $("room-input").value.trim();

    if (!playerName()) {
        return notify("Önce adını yaz!");
    }

    if (!/^\d{6}$/.test(code)) {
        return notify("6 haneli oda kodunu gir.");
    }

    if (!socket.connected) {
        return notify("Sunucuya bağlanılıyor...");
    }

    socket.emit("join_game", {
        name: playerName(),
        code: code
    });
};

$("copy-btn").onclick = async () => {
    try {
        await navigator.clipboard.writeText(roomCode);
        notify("Oda kodu kopyalandı!");
    } catch {
        notify("Oda kodun: " + roomCode);
    }
};

socket.on("room_joined", data => {
    roomCode = data.code;
    $("room-code").textContent = roomCode;
    showScreen("lobby-screen");
});

socket.on("room_update", data => {
    isHost = data.host === socket.id;

    renderPlayers("lobby-players", data.players);

    $("host-controls").classList.toggle("hidden", !isHost);

    $("start-btn").disabled = data.players.length !== 2;

    $("lobby-status").textContent =
        data.players.length === 2
            ? "İki oyuncu hazır!"
            : "Rakibin bekleniyor...";
});

$("start-btn").onclick = () => {
    socket.emit("start_game", {
        category: $("category").value,
        count: Number($("question-count").value)
    });
};

function startTimer(duration) {
    clearInterval(timerInterval);

    const endTime = Date.now() + duration * 1000;

    function update() {
        const remaining = Math.max(0, endTime - Date.now());
        const seconds = Math.ceil(remaining / 1000);

        $("timer-number").textContent = seconds;

        $("timer-bar").style.width =
            (remaining / (duration * 1000) * 100) + "%";

        $("timer-number").style.color =
            seconds <= 5 ? "#ef4444" : "#fbbf24";

        if (remaining <= 0) {
            clearInterval(timerInterval);

            document.querySelectorAll("#answers button")
                .forEach(button => button.disabled = true);

            $("answer-status").textContent = "Süre doldu!";
        }
    }

    update();
    timerInterval = setInterval(update, 100);
}

socket.on("new_question", data => {
    showScreen("game-screen");

    currentRound = data.round;
    selectedAnswer = -1;

    $("question-number").textContent =
        `Soru ${data.number}/${data.total}`;

    $("question-category").textContent = data.category;
    $("difficulty").textContent = data.difficulty;
    $("question-text").textContent = data.question;
    $("answer-status").textContent = "";

    renderPlayers("scoreboard", data.players);

    const answers = $("answers");
    answers.replaceChildren();

    data.options.forEach((option, index) => {
        const button = document.createElement("button");

        button.textContent =
            String.fromCharCode(65 + index) + ". " + option;

        button.onclick = () => {
            if (selectedAnswer !== -1) return;

            selectedAnswer = index;

            answers.querySelectorAll("button")
                .forEach(btn => btn.disabled = true);

            button.classList.add("selected");

            socket.emit("submit_answer", {
                answer: index,
                round: currentRound
            });

            $("answer-status").textContent =
                "Cevabın gönderildi. Rakibin bekleniyor...";
        };

        answers.appendChild(button);
    });

    startTimer(data.duration);
});

socket.on("answer_saved", data => {
    $("answer-status").textContent = data.message;
});

socket.on("answer_count", data => {
    $("answer-status").textContent =
        `${data.count}/2 oyuncu cevap verdi.`;
});

socket.on("question_result", data => {
    clearInterval(timerInterval);

    document.querySelectorAll("#answers button")
        .forEach((button, index) => {
            button.disabled = true;

            if (index === data.correct) {
                button.classList.add("correct");
            } else if (index === selectedAnswer) {
                button.classList.add("wrong");
            }
        });

    const myAnswer = data.answers[socket.id];

    if (myAnswer && myAnswer.answer === data.correct) {
        $("answer-status").textContent =
            `🎉 Doğru cevap! +${myAnswer.points} puan`;
    } else if (myAnswer) {
        $("answer-status").textContent = "❌ Yanlış cevap!";
    } else {
        $("answer-status").textContent = "⏱️ Cevap veremedin.";
    }

    renderPlayers("scoreboard", data.players);
});

socket.on("game_over", data => {
    clearInterval(timerInterval);

    showScreen("result-screen");

    if (data.draw) {
        $("winner-text").textContent = "🤝 Berabere!";
        $("result-message").textContent = "İkiniz de harikaydınız!";
    } else {
        $("winner-text").textContent =
            data.players[0].name + " kazandı!";

        $("result-message").textContent =
            "Bilgi savaşının şampiyonu belli oldu!";
    }

    renderPlayers("final-scores", data.players);
});

$("rematch-btn").onclick = () => {
    showScreen("lobby-screen");
};

$("home-btn").onclick = () => {
    window.location.reload();
};

socket.on("player_left", data => {
    clearInterval(timerInterval);
    notify(data.message);
    showScreen("lobby-screen");
});

socket.on("error_message", data => {
    notify(data.message);
});

socket.on("disconnect", () => {
    clearInterval(timerInterval);
    roomCode = "";
    currentRound = "";
    selectedAnswer = -1;
    showScreen("home-screen");
    notify("Sunucu bağlantısı kesildi.");
});

socket.on("connect_error", () => {
    notify("Sunucuya bağlanılamadı.");
});
