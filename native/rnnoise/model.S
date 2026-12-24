/* The trained network, straight from model.bin */
    .section .rdata,"dr"
    .balign 64
    .globl rnn_blob
rnn_blob:
    .incbin "model.bin"
    .globl rnn_blob_end
rnn_blob_end:
    .byte 0
