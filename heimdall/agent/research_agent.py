from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware


from heimdall.agent.tools import build_tools
from heimdall.config.agent_model import model
from heimdall.schemas.schemas import FetchedArticle, ResearchResult
from heimdall.config.agent_prompt import RESEARCH_AGENT_SYSTEM_PROMPT



def build_research_agent(article_cache: dict[str, FetchedArticle]):
    """Build the Heimdall topic research agent."""
    return create_agent(
        model=model,
        tools=build_tools(article_cache),
        system_prompt=RESEARCH_AGENT_SYSTEM_PROMPT,
        response_format=ResearchResult,
        middleware=[
            ModelCallLimitMiddleware(run_limit=15, exit_behavior="end"),
            ToolCallLimitMiddleware(
                tool_name="search_rss",
                run_limit=1,
                exit_behavior="continue",
            ),
        ],
    )


