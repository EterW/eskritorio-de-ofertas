from __future__ import annotations



def test_database_persists_chat_and_agent(repository):
    repository.add_chat_message("user", "olá")
    repository.add_chat_message("assistant", "bom dia")
    repository.seed_agents([{"id": "diretor", "name": "Diretor", "role": "Orquestrador"}])
    repository.update_agent("diretor", status="TRABALHANDO", last_action="teste")
    repository.add_agent_log("diretor", "ação registrada")

    messages = repository.recent_chat_messages(limit=10)
    agent = repository.get_agent("diretor")
    logs = repository.recent_agent_logs("diretor")

    assert [message.content for message in messages] == ["olá", "bom dia"]
    assert agent is not None
    assert agent.status == "TRABALHANDO"
    assert logs[-1]["message"] == "ação registrada"


def test_database_is_safe_to_reopen(temp_settings):
    from escritorio.dados.database import create_database

    create_database(temp_settings.db_path)
    create_database(temp_settings.db_path)
    assert temp_settings.db_path.exists()
