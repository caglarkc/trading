import { spawn } from 'node:child_process';
import { createServer } from 'vite';

const sshTarget = process.env.TRADING_OBSERVER_SSH_TARGET;
let stopping = false;
let ssh;
let retry;

function connect() {
  ssh = spawn('ssh', [
    '-N', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
    '-o', 'ExitOnForwardFailure=yes', '-o', 'ServerAliveInterval=15',
    '-o', 'ServerAliveCountMax=2', '-L', '127.0.0.1:18883:127.0.0.1:18880',
    '--', sshTarget,
  ], { stdio: ['ignore', 'ignore', 'inherit'] });

  ssh.on('error', (error) => console.error('SSH connection failed:', error.message));
  ssh.on('close', () => {
    if (!stopping) retry = setTimeout(connect, 10000);
  });
}

const server = await createServer();
await server.listen();
if (sshTarget) connect();
server.printUrls();

async function stop() {
  if (stopping) return;
  stopping = true;
  clearTimeout(retry);
  ssh?.kill('SIGTERM');
  await server.close();
  process.exit(0);
}

process.on('SIGINT', stop);
process.on('SIGTERM', stop);
