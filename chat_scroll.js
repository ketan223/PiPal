export default function ({ data: chatId }) {
    let frame = 0;

    function showNewQuestion() {
        frame = 0;
        const transcript = document.querySelector(".st-key-conversation");
        const students = transcript?.querySelectorAll('[class*="st-key-student_"]');
        if (!students?.length) return;

        const last = students[students.length - 1];
        const target = chatId + ":" + students.length;
        if (transcript.dataset.pipalAnchor === target) return;

        transcript.dataset.pipalAnchor = target;
        transcript.scrollTop +=
            last.getBoundingClientRect().top - transcript.getBoundingClientRect().top - 8;
    }

    function schedule() {
        if (!frame) frame = requestAnimationFrame(showNewQuestion);
    }

    const observer = new MutationObserver(schedule);
    observer.observe(document.querySelector(".stApp") ?? document.body, {
        childList: true,
        subtree: true,
    });
    schedule();
    return () => {
        observer.disconnect();
        cancelAnimationFrame(frame);
    };
}
