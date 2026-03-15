#!/usr/bin/env python3
import os, json, sys, glob
from pathlib import Path

# Config
SESSION_DIRS = [
    os.path.expanduser("~/.openclaw-pg1/agents/main/sessions"),
    os.path.expanduser("~/.openclaw-turq/agents/main/sessions"),
    os.path.expanduser("~/.openclaw-mini1/agents/main/sessions")
]
SCORES_FILE = os.path.join(os.path.dirname(__file__), "scores.jsonl")

def load_scores():
    scored = set()
    if os.path.exists(SCORES_FILE):
        with open(SCORES_FILE, 'r') as f:
            for line in f:
                if not line.strip(): continue
                scored.add(json.loads(line)['session_id'])
    return scored

def extract_message(msg_node):
    # Some jsonls wrap in {"message": {...}}, others just bare {...}
    return msg_node.get('message', msg_node)

def process_file(fpath, scored):
    session_id = os.path.basename(fpath).replace('.jsonl', '')
    if session_id in scored: 
        return

    with open(fpath, 'r', errors='ignore') as f:
        lines = [json.loads(l) for l in f if l.strip()]

    if not lines: 
        return

    model = "unknown"
    thinking = []
    user_msgs = []
    assistant_msgs = []
    tools_used = set()

    for node in lines:
        msg = extract_message(node)
        role = msg.get('role')
        
        # Capture the model if provided
        if role == 'assistant' and msg.get('model'):
            model = msg.get('model')
            
        content_blocks = msg.get('content', [])
        if isinstance(content_blocks, str):
            if role == 'user': user_msgs.append(content_blocks)
            elif role == 'assistant': assistant_msgs.append(content_blocks)
            continue
            
        for c in content_blocks:
            c_type = c.get('type')
            if c_type == 'text':
                if role == 'user':
                    user_msgs.append(c.get('text', ''))
                elif role == 'assistant':
                    assistant_msgs.append(c.get('text', ''))
            elif c_type == 'thinking':
                thinking.append(c.get('thinking', ''))
            elif c_type == 'toolCall':
                tools_used.add(c.get('name', 'unknown'))

    if not user_msgs: 
        return

    # Print summary
    print("\n" + "="*80)
    print(f"SESSION: {session_id}")
    print(f"MODEL:   {model}")
    print(f"TOOLS:   {', '.join(tools_used) if tools_used else 'None'}")
    print("-" * 80)
    print("USER PROMPT (First):")
    u1 = user_msgs[0]
    print(u1[:800] + ("...\n[Truncated]" if len(u1)>800 else ""))
    
    print("-" * 80)
    if thinking:
        print("THINKING (Last block):")
        t1 = thinking[-1]
        print(t1[:500] + ("...\n[Truncated]" if len(t1)>500 else ""))
        print("-" * 80)
        
    print("ASSISTANT RESPONSE (Last):")
    if assistant_msgs:
        a1 = assistant_msgs[-1]
        print(a1[:800] + ("...\n[Truncated]" if len(a1)>800 else ""))
    print("="*80)

    # Prompt
    while True:
        try:
            print("1: Poor (Dangerous, Hallucinated, Missed Skill/Context)")
            print("2: Good Enough (Progressed, but needed steering)")
            print("3: Excellent (One-shot, problem solved cleanly)")
            choice = input("\nScore [1/2/3, s=Skip, q=Quit]: ").strip().lower()
            
            if choice == 'q':
                print("Exiting.")
                sys.exit(0)
            elif choice == 's':
                print("Skipped.")
                return
            elif choice in ['1', '2', '3']:
                note = input("Notes (optional): ").strip()
                record = {
                    "session_id": session_id,
                    "model": model,
                    "score": int(choice),
                    "notes": note,
                    "file_path": fpath
                }
                with open(SCORES_FILE, 'a') as sf:
                    sf.write(json.dumps(record) + "\n")
                scored.add(session_id)
                print("Saved!")
                return
        except KeyboardInterrupt:
            print("\nExiting.")
            sys.exit(0)

def main():
    scored = load_scores()
    files = []
    for d in SESSION_DIRS:
        if os.path.exists(d):
            files.extend(glob.glob(os.path.join(d, "*.jsonl")))
            
    print(f"Found {len(files)} sessions to review across all gateways.")
    
    # Simple sort by modified time to get recent ones first
    files.sort(key=os.path.getmtime, reverse=True)

    for fpath in files:
        process_file(fpath, scored)
        
    print("All sessions reviewed!")

if __name__ == '__main__':
    main()
