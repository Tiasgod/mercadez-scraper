import json

def render(data): return json.dumps(data,ensure_ascii=False,indent=2)
