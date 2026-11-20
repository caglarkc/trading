package domain

import "github.com/google/uuid"

var WalletCodes = []string{"US-FAST", "US-EVENT", "US-PATIENT", "US-ALGO-FAST", "US-ALGO-EVENT", "US-ALGO-PATIENT", "US-ALGO-MOMENTUM", "US-ALGO-DEFENSIVE"}

func WalletID(code string) uuid.UUID {
	return uuid.NewSHA1(uuid.NameSpaceURL, []byte("trading:wallet:"+code))
}
