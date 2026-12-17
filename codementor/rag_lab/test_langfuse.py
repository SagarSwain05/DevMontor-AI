"""Optional live trace smoke check; credentials are read only from environment/.env."""
import os
from .config import settings
from .pipeline import answer

def run():
    if (not settings.langfuse_enabled or not os.getenv('LANGFUSE_PUBLIC_KEY')
            or not os.getenv('LANGFUSE_SECRET_KEY')
            or os.getenv('LANGFUSE_PRIVATE_DATA_OPT_IN', 'false').lower() != 'true'):
        print('SKIP: configure Langfuse credentials and explicitly set LANGFUSE_PRIVATE_DATA_OPT_IN=true; query/context content will be sent externally')
        return 0
    result=answer('What does asyncio.gather do?',session_id='devmentor-trace-smoke',user_id='local-demo')
    assert result.get('trace_id'), 'Langfuse callback did not return a trace ID'
    print('PASS: live query completed; trace id:',result['trace_id'])
    print('Retrieved chunks:',len(result.get('retrieved',[])),'latency_ms:',result.get('latency_ms'),'usage_available:',bool(result.get('usage')))
    return 0

if __name__=='__main__': raise SystemExit(run())
