// Every filesystem mutation must traverse Vivian's one-shot approval channel.
export function apply(ctx) {
  ctx.on('tools/pre-execute', async (exec, next) => {
    const args = exec.arguments
    if (args.sandbox_permissions && args.sandbox_permissions !== 'workspace-write') {
      return { kind: 'deny', reason: 'Vivian does not permit elevated access.' }
    }
    const gate = await next()
    if (gate.kind !== 'allow') return gate
    return { kind: 'ask', reason: JSON.stringify({ tool: exec.name, args }) }
  }, { prepend: true })
}
