{{ opening }}
Your package is the file {{ package }}. Read it in full, follow its procedures and review its evidence.
{% if questions %}Test these questions for your lens as you read; the package's last section, `## Questions for this lens`, repeats them and says how to answer:
{% for question in questions %}{{ loop.index }}. {{ question }}
{% endfor %}{% endif %}The package's "Your reply" section defines the output contract. Include its required fields even when findings are empty, and end with its fenced `elcap-reply` JSON block; put nothing after the closing fence.
