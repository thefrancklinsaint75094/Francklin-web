-- Dépenses et remises notées par le ravitailleur (charge, invest, remis au dispatch), avec la photo du ticket :
-- « proposed » tant que le dispatch ne les a pas validées (ni dans son solde ni dans RAVI), puis « ok » ou « refused ».
alter table ravi_moves add column if not exists status text not null default 'ok'
  check (status in ('ok', 'proposed', 'refused'));
alter table ravi_moves add column if not exists photo_file_id text;        -- photo du ticket (Telegram)
alter table ravi_moves add column if not exists decided_by uuid references users(id);
alter table ravi_moves add column if not exists decided_at timestamptz;
