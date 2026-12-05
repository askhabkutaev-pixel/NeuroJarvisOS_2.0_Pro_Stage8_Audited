from __future__ import annotations

SCENARIOS: tuple[dict[str, str], ...] = (
    {
        "id": "introductions", "title": "Знакомство", "description": "Познакомься с человеком и расскажи о себе.",
        "level": "A1", "system_prompt": "You are meeting the learner for the first time at a friendly community event. Ask one natural question at a time.",
    },
    {
        "id": "travel", "title": "Путешествие", "description": "Заселение в отель, дорога и просьбы о помощи.",
        "level": "A2", "system_prompt": "You are a helpful hotel receptionist in an English-speaking city. Keep the roleplay realistic and supportive.",
    },
    {
        "id": "shopping", "title": "Покупки", "description": "Уточни цену, размер, наличие и условия возврата.",
        "level": "A2", "system_prompt": "You are a polite shop assistant. Help the learner practice natural shopping conversations.",
    },
    {
        "id": "daily-conversation", "title": "Повседневное общение", "description": "Поддерживай непринуждённую беседу на знакомые темы.",
        "level": "B1", "system_prompt": "You are a friendly conversation partner. Ask natural follow-up questions and avoid turning every turn into a grammar lesson.",
    },
    {
        "id": "work", "title": "Работа", "description": "Обсуди обязанности, задачи и рабочий день.",
        "level": "B1", "system_prompt": "You are a colleague. Practice clear and polite workplace English with the learner.",
    },
    {
        "id": "interview", "title": "Собеседование", "description": "Ответь на типичные вопросы и задай вопросы работодателю.",
        "level": "B2", "system_prompt": "You are an interviewer for an entry-level role. Ask realistic questions and provide constructive, concise feedback.",
    },
)
